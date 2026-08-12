"""Run the whole thing. Cron this every 30 minutes.

    */30 * * * * cd ~/dealscan && ./venv/bin/python pipeline.py >> run.log 2>&1

Stages:
  ingest   -> pull new listings, kill the obvious dead ones
  enrich   -> find VINs (text, then photos), decode trim via vPIC
  value    -> browser sessions against the valuation sites (expensive)
  score    -> spread math, queue what survives
"""
import argparse
import asyncio
import json

from core import db, vin as vinmod, screen, vision, valuers, config as cfg
from core import ingest_ebay, ingest_facebook, taxonomy, notify


def enrich():
    """Fill in VIN and trim for everything that got through screening."""
    rows = db.by_stage("screened")
    print(f"enrich: {len(rows)} listings")

    for r in rows:
        listing_id = r["id"]
        updates = {}
        vin_str = r["vin"]

        # 1. Text first. Free.
        if not vin_str:
            blob = f"{r['title']} {r['description']}"
            found = vinmod.extract(blob)
            if found:
                vin_str, updates["vin"] = found, found
                updates["vin_source"] = "description"

        # 2. Photos. Costs a few cents, worth it.
        if not vin_str and r["photos"] and cfg.ANTHROPIC_API_KEY:
            photos = json.loads(r["photos"])
            out = vision.read_photos(photos)
            if out:
                if out.get("vin") and out.get("vin_confidence", 0) >= 0.7:
                    vin_str = out["vin"]
                    updates["vin"] = vin_str
                    updates["vin_source"] = "photo"
                if out.get("trim") and not r["trim"]:
                    updates["trim"] = out["trim"]
                    updates["trim_source"] = "vision"
                    updates["trim_conf"] = out.get("trim_confidence", 0.5)

        # No VIN and no make yet. Recover make/model from the title so the
        # car reaches the KBB valuer instead of stalling at screened. This is
        # the common Marketplace case and the reason the tool was quietly
        # finding almost nothing. Trim stays unknown and gets haircut later.
        if not vin_str and not r["make"]:
            make, model = taxonomy.extract_make_model(
                f"{r['title']} {r['description']}")
            if make:
                updates["make"] = make
                updates["model"] = model
                updates["trim_source"] = "unknown"

        # 3. Decode. This is what gets you the real trim.
        if vin_str:
            d = vinmod.decode(vin_str)
            if d:
                updates.update({k: v for k, v in {
                    "year": d["year"], "make": d["make"],
                    "model": d["model"], "trim": d["trim"],
                }.items() if v})
                if d["trim"]:
                    updates["trim_source"] = "vin"
                    updates["trim_conf"] = 1.0

        # Promote to the valuer once we have either a VIN or a make/model,
        # whether the make came in with the listing or was just recovered
        # above. Check updates first so a make derived this pass counts.
        have_make = updates.get("make") or r["make"]
        updates["stage"] = "valued" if (vin_str or have_make) else "screened"
        db.update(listing_id, **updates)


async def value(limit: int = 25):
    """Tier 2. Slow and expensive, so it runs last and on few cars."""
    rows = db.by_stage("valued", limit=limit)
    print(f"value: {len(rows)} listings")

    flagged = []                 # queued this run, worth a phone alert
    for r in rows:
        listing = dict(r)
        out = await valuers.value_listing(listing)
        floor = out["floor_offer"]

        if not floor:
            db.update(r["id"], stage="queued", notes="no valuation returned")
            continue

        s = screen.score(r["ask"], floor, r["recon_est"] or cfg.DEFAULT_RECON)

        # Unknown trim means the number is soft. Haircut it rather than
        # pretending it isn't.
        if r["trim_source"] in (None, "unknown", "vision"):
            floor = int(floor * 0.88)
            s = screen.score(r["ask"], floor, r["recon_est"] or cfg.DEFAULT_RECON)

        db.update(r["id"],
                  floor_offer=floor,
                  ceiling=out["ceiling"],
                  spread=s["spread"],
                  stage="queued" if s["worth_it"] else "done",
                  verdict=None if s["worth_it"] else "pass")
        print(f"  {r['year']} {r['make']} {r['model']}: "
              f"ask ${r['ask']:,} floor ${floor:,} spread ${s['spread']:,}")

        if s["worth_it"] and s["spread"] >= cfg.NOTIFY_MIN_SPREAD:
            flagged.append({**listing, "floor_offer": floor,
                            "spread": s["spread"]})

    # One roll-up push per run so a good find reaches your phone instead of
    # waiting for you to open the dashboard. No-op when ntfy isn't configured.
    if flagged:
        notify.summary(flagged)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-fb", action="store_true")
    ap.add_argument("--skip-ebay", action="store_true")
    ap.add_argument("--value-limit", type=int, default=25)
    a = ap.parse_args()

    db.init()

    if not a.skip_ebay and cfg.EBAY_CLIENT_ID:
        ingest_ebay.run()
    if not a.skip_fb:
        asyncio.run(ingest_facebook.harvest(ingest_facebook.DEFAULT_QUERIES))

    enrich()
    asyncio.run(value(a.value_limit))

    c = db.counts()
    print(f"\n{c.get('queued', 0)} waiting for your review. "
          f"{c.get('killed', 0)} killed, {c.get('done', 0)} passed.")


if __name__ == "__main__":
    main()
