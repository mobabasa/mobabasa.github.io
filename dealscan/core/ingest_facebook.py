"""Facebook Marketplace ingest.

There is no API. This drives a real browser against your own logged-in
session, the same pages you'd scroll by hand. Keep it slow and keep the
volume low: you're replacing your own scrolling, not building a crawler.

First run: `python -m core.ingest_facebook --login`, log in by hand once,
and the session persists in .sessions/ so you never do it again.

Selectors on Marketplace change often. When this stops returning rows,
the fix is almost always in CARD_SEL below.
"""
import argparse
import asyncio
import json
import random
import re

from playwright.async_api import async_playwright

from . import config as cfg
from . import db, vin as vinmod, screen, taxonomy

SEARCH_URL = (
    "https://www.facebook.com/marketplace/{loc}/search"
    "?query={q}&minPrice={lo}&maxPrice={hi}&daysSinceListed=1"
    "&sortBy=creation_time_descend"
)

# Marketplace renders result cards as links to /marketplace/item/<id>/.
# That URL shape is far more stable than any generated class name.
CARD_SEL = 'a[href*="/marketplace/item/"]'
ITEM_ID_RE = re.compile(r"/marketplace/item/(\d+)")


async def _new_context(pw, headed=False):
    cfg.SESSION_DIR.mkdir(exist_ok=True)
    return await pw.chromium.launch_persistent_context(
        user_data_dir=str(cfg.SESSION_DIR / "fb"),
        headless=not headed,
        viewport={"width": 1400, "height": 1000},
        args=["--disable-blink-features=AutomationControlled"],
    )


async def login():
    async with async_playwright() as pw:
        ctx = await _new_context(pw, headed=True)
        page = await ctx.new_page()
        await page.goto("https://www.facebook.com/marketplace/")
        print("Log in in the browser window, then press Enter here.")
        await asyncio.get_event_loop().run_in_executor(None, input)
        await ctx.close()
        print("Session saved to .sessions/fb")


async def _scrape_card(page, href):
    """Open one listing and pull the fields the card doesn't carry:
    description, mileage, title status, full photo set."""
    await page.goto(href, wait_until="domcontentloaded")
    await page.wait_for_timeout(random.randint(1200, 2600))

    async def text_of(sel):
        el = await page.query_selector(sel)
        return (await el.inner_text()).strip() if el else ""

    body = await page.inner_text("body")

    # "See more" hides most of the description
    try:
        more = await page.query_selector('div[role="button"]:has-text("See more")')
        if more:
            await more.click()
            await page.wait_for_timeout(500)
            body = await page.inner_text("body")
    except Exception:
        pass

    photos = []
    for img in await page.query_selector_all('img[src*="scontent"]'):
        src = await img.get_attribute("src")
        if src and src not in photos:
            photos.append(src)

    title = await text_of("h1") or await page.title()

    price = None
    pm = re.search(r"\$([\d,]{3,9})", body)
    if pm:
        price = int(pm.group(1).replace(",", ""))

    # Marketplace vehicle listings surface title status as its own line
    tstat = ""
    tm = re.search(r"(clean|salvage|rebuilt|lien|missing)\s+title", body, re.I)
    if tm:
        tstat = tm.group(0)

    return {
        "title": title,
        "description": body[:6000],
        "ask": price,
        "title_status": tstat,
        "photos": photos[:12],
    }


async def harvest(queries: list[str], location: str = "detroit", per_query=25):
    db.init()
    added = 0
    async with async_playwright() as pw:
        ctx = await _new_context(pw)
        page = await ctx.new_page()

        for q in queries:
            url = SEARCH_URL.format(loc=location, q=q.replace(" ", "%20"),
                                    lo=cfg.MIN_ASK, hi=cfg.MAX_ASK)
            await page.goto(url, wait_until="domcontentloaded")
            await page.wait_for_timeout(3000)

            for _ in range(3):                       # lazy-loaded grid
                await page.mouse.wheel(0, 4000)
                await page.wait_for_timeout(random.randint(900, 1800))

            hrefs = []
            for a in await page.query_selector_all(CARD_SEL):
                h = await a.get_attribute("href")
                if h:
                    hrefs.append("https://www.facebook.com" + h.split("?")[0]
                                 if h.startswith("/") else h)
            hrefs = list(dict.fromkeys(hrefs))[:per_query]
            print(f"  '{q}': {len(hrefs)} cards")

            detail = await ctx.new_page()
            for href in hrefs:
                m = ITEM_ID_RE.search(href)
                if not m:
                    continue
                item_id = m.group(1)
                try:
                    d = await _scrape_card(detail, href)
                except Exception as e:
                    print(f"    skip {item_id}: {e}")
                    continue

                blob = f"{d['title']} {d['description']}"
                row = {
                    "source": "facebook",
                    "source_id": item_id,
                    "url": href,
                    "title": d["title"],
                    "description": d["description"],
                    "ask": d["ask"],
                    "year": vinmod.guess_year(blob),
                    "mileage": vinmod.guess_mileage(blob),
                    "location": location,
                    "photos": json.dumps(d["photos"]),
                }
                found_vin = vinmod.extract(blob)
                if found_vin:
                    row["vin"] = found_vin
                    row["vin_source"] = "description"

                # No VIN is the common case on Marketplace. Recover make and
                # model from the title (the search query is the strongest
                # hint) so the car can still reach the KBB year/make/model
                # valuer instead of dying at the screened stage. Trim stays
                # unknown, so the valuation gets haircut downstream.
                if not found_vin:
                    make, model = taxonomy.extract_make_model(f"{q} {blob}")
                    if make:
                        row["make"] = make
                        row["model"] = model
                        row["trim_source"] = "unknown"

                check = dict(row, title_status=d["title_status"])
                reason = screen.kill_check(check)
                recon, _ = screen.estimate_recon(check)
                row["recon_est"] = recon
                row["stage"] = "killed" if reason else "screened"
                row["kill_reason"] = reason

                if db.upsert_listing(row):
                    added += 1

                await asyncio.sleep(random.uniform(2.0, 4.5))
            await detail.close()

        await ctx.close()
    print(f"facebook: {added} new")
    return added


DEFAULT_QUERIES = [
    "charger", "challenger", "mustang", "f150", "silverado",
    "camry", "accord", "civic", "altima", "fusion", "explorer",
    "grand cherokee", "wrangler", "tacoma", "4runner",
]

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--login", action="store_true")
    ap.add_argument("--queries", nargs="*", default=DEFAULT_QUERIES)
    ap.add_argument("--location", default="detroit")
    a = ap.parse_args()
    asyncio.run(login() if a.login else harvest(a.queries, a.location))
