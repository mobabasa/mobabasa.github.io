# CLAUDE.md

Context for Claude Code working on this repo. Read before making changes.

## What this is

A personal deal-finding tool for a car flipper in Northville, MI. It watches
Facebook Marketplace and eBay Motors for underpriced cars, pulls real cash
offers from the consumer valuation sites, and queues anything with a spread
worth a phone call.

Personal use only. Not a product, not resold, not aggregating listings for
anyone else. It automates lookups the owner would otherwise do by hand, one
browser tab at a time. Keep it that way: no multi-user features, no listing
redistribution, no scaling the request volume.

The owner flips cars actively (recent: 2013 Charger with a 5.7 Hemi swap,
2016 Audi A4, evaluating a 2014 Fusion EcoBoost). He has a Michigan Front End
& Steering Mechanic cert and does his own work, so recon estimates should
assume owner labor, not shop rates.

## Decisions already made, do not relitigate

**There is no shared valuation API.** CarGurus, Carvana, and CarMax each run
proprietary models. Do not go looking for a unified endpoint. It does not
exist.

**Manheim MMR is the number we actually want and we don't have it.** MMR is
live auction transaction data, the true dealer-buy figure, and it requires a
dealer license. The owner's employer (Metrotech Automotive Group, Dearborn)
may have one. If MMR access ever arrives, it replaces all four scrapers in
`core/valuers.py` with one API call and everything downstream gets more
accurate. Build toward that seam; don't couple the scoring logic tightly to
the scrapers.

**We do not extract private API keys from these sites' JS bundles.** Not the
approach. Those keys are origin-locked and rotate on deploy, so it also
doesn't work. Public consumer flows via Playwright only.

**CarMax and Carvana offers outrank everything else** because they are real
binding offers, not estimates. They're the floor *and* the exit. Cars.com is
Black Book backed so it's wholesale-anchored. KBB trade-in is a dealer-buy
proxy. CarGurus IMV is retail, useful for pricing the resale, not the buy.
The `binding` flag in the `valuations` table encodes this; respect it.

**Branded titles are an instant kill.** CarMax and Carvana won't buy them at
any price, which removes the exit entirely. No matter how cheap the car
looks, it's dead. This filter runs before anything expensive.

## Architecture

```
pipeline.py            orchestrator, cron this every 30 min
core/config.py         all tunables live here, nothing hardcoded elsewhere
core/db.py             SQLite, two tables: listings + valuations
core/vin.py            VIN regex, check digit, vPIC decode, mileage/year parse
core/taxonomy.py       make/model recovery from title text when there's no VIN
core/screen.py         tier 1 kill filters, recon estimate, spread scoring
core/ingest_ebay.py    eBay Browse API (OAuth client credentials)
core/ingest_facebook.py Playwright against a persistent logged-in session
core/valuers.py        tier 2 Playwright scrapers for the four valuation sites
core/vision.py         Anthropic vision API, reads VINs off listing photos
core/notify.py         ntfy.sh push alert when a car clears the notify bar
app.py                 FastAPI review dashboard
templates/index.html   single template, no build step
```

Stage machine in `listings.stage`:
`new -> killed | screened -> valued -> queued | done`

The two-tier split is load-bearing. Tier 1 is cheap and runs on everything.
Tier 2 spins up browser sessions and runs only on survivors. You cannot run
four headless browser sessions against 400 listings a day and expect it to
finish. If you add a data source, put its cheap filter in tier 1.

## Verified working (tested, don't assume broken)

- VIN check digit validation. Uses a proper transliteration dict. Confirmed
  against `1HGCM82633A004352` (valid) and a corrupted variant (rejected).
- vPIC decode. Free, keyless, returns real trim. This is the highest-value
  call in the pipeline because trim is where the entire spread lives.
- Mileage parsing across the four formats sellers use: `140k`, `98,000 miles`,
  `210000 mi`, `85k`.
- Kill filters and spread math.
- Dashboard rendering, desktop and mobile.

## Known unverified / expected to break

**`core/valuers.py` selectors are plausible, not confirmed.** There was no
live session against CarMax, Carvana, Cars.com, or KBB when this was written.
Every one of those sites A/B tests its funnel. When a valuer returns `None`
or an `error` key, run with `headed=True` and watch where it stalls. This is
expected maintenance, roughly an hour a month, not a bug to be shocked by.

**`CARD_SEL` in `core/ingest_facebook.py`** is anchored on the
`/marketplace/item/` URL shape rather than generated class names, which is
the most stable thing available. It will still break eventually.

When fixing a selector, prefer: URL shape > ARIA role > stable attribute >
text content > class name. Never anchor on a generated class.

## The trim problem (the core difficulty)

Most Marketplace listings have no VIN and no plate. No VIN means no trim, and
trim *is* the spread. A 2013 Charger is a $6K V6 SE or a $14K R/T. A YMM-only
valuation averages across trims and is wrong for both.

Escalation, cheapest first:
1. Regex the description. Free. Sellers paste VINs more than you'd think.
2. Vision model on photos. Windshield dash plate, door jamb sticker, window
   sticker. Costs cents. This is where the AI layer actually earns its keep.
3. Infer trim from badges, wheels, exhaust, interior. Stored with a
   confidence score, never treated as fact.
4. Still unknown: haircut the floor offer 12% and only flag if it still
   clears. A car cheap enough to profit as a base model is worth a call
   regardless of what it turns out to be.

Even step 4 needs a make and model to get a number, and a VIN-less listing
has neither set (make/model only ever came from a VIN decode). That is why
`core/taxonomy.py` recovers make/model from the title before the valuer runs.
Without it, no-VIN cars stalled at the `screened` stage and were never valued
or surfaced, which is most of Marketplace. Trim is still unknown after this,
so `trim_source` is set to `unknown` and the 12% haircut applies.

**An OCR'd VIN that fails its check digit is discarded, not used.** One
misread character produces a valid-looking VIN for a completely different
car, which is worse than having no VIN. `core/vision.py` enforces this.
Do not relax it.

## THE OPEN TASK, highest priority

`YOUR_TIME = 400` and `DEFAULT_RECON = 1200` in `core/config.py` are guesses.
Every number this tool reports flows through them. Until they're calibrated,
the tool is a number generator, not a decision aid.

Calibration job: run the completed Charger and Audi A4 flips through the
scoring backward. Feed in actual purchase price, actual money spent, actual
sale price. If `screen.score()` doesn't reproduce what was actually cleared,
the constants are wrong. Adjust until it matches on both cars.

Do this before trusting a single live flag. If the owner asks you to add
features before this is done, say so.

## Conventions

- No em dashes in comments, docs, or copy. Plain confident register, active
  voice, no filler.
- Comments explain *why*, especially where a choice is non-obvious (why
  binding offers outrank estimates, why the check digit gate exists). Skip
  comments that restate the code.
- All tunables in `core/config.py`. If you find a magic number elsewhere,
  move it.
- Keep `asyncio.sleep` calls between requests. They are not padding. At a few
  cars a day nothing here looks like abuse; strip the delays and the session
  gets killed and has to be rebuilt by hand.
- SQLite stays. No Postgres, no ORM, no Docker. This runs on a homelab box
  behind an existing Cloudflare Tunnel and should stay boring.
- Single-file template, no build step. Don't introduce a frontend toolchain.

## Dashboard design notes

The signature element is the spread bar: margin rendered as a physical width
so a screen of listings can be triaged without reading numbers. Gold band is
profit, red is negative, hatched segment is all-in cost, tick marks the ask.
Palette is steel and gold, type is Archivo with IBM Plex Mono for all
figures (tabular numerals so columns align). If you touch the UI, keep the
bar as the one bold element and keep everything else quiet.

## Reasonable next work, roughly in order

1. Calibrate the economics constants (see above). Blocks everything else.
2. Verify and fix the four valuer selectors against live sessions.
3. Backfill: re-run valuation on `done` listings weekly, since offers move.
4. Done. Push alert via `core/notify.py` (ntfy.sh) fires when a queued car
   clears `NOTIFY_MIN_SPREAD`. Set `NTFY_TOPIC` to turn it on.
5. Track outcomes. Log what was actually bought and cleared, then compare
   predicted spread to realized spread. This is the only way to know if the
   thing works.
6. MMR integration if a dealer license materializes.

## Setup

```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
playwright install chromium
cp .env.example .env          # fill in what's available
set -a && source .env && set +a
python -m core.ingest_facebook --login    # once, session persists
python pipeline.py
uvicorn app:app --host 0.0.0.0 --port 8080
```

Only `EBAY_CLIENT_ID` / `EBAY_CLIENT_SECRET` (free, developer.ebay.com) and
`ANTHROPIC_API_KEY` are needed. vPIC needs no key. Everything degrades
gracefully if a key is missing.
