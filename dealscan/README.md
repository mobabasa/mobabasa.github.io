# dealscan

Scans Marketplace and eBay Motors for cars, pulls real cash offers from the
consumer valuation sites, and queues anything with a spread worth a phone call.

Personal tool. Replaces the retyping, not your judgment.

## Setup

```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
playwright install chromium

cp .env.example .env      # fill in what you have
set -a && source .env && set +a

python -m core.ingest_facebook --login    # log in once, session persists
python pipeline.py
uvicorn app:app --host 0.0.0.0 --port 8080
```

Point your existing Cloudflare Tunnel at 8080 and it's on your phone.

Cron it:

```
*/30 * * * * cd ~/dealscan && ./venv/bin/python pipeline.py >> run.log 2>&1
```

## How it flows

```
ingest    Marketplace (Playwright) + eBay Motors (Browse API)
   |      kill branded titles immediately, they have no exit
screen    price bounds, year, mileage, "parts only" language
   |      recon estimated from the seller's own words
enrich    VIN from text -> VIN from photos -> vPIC decode for trim
   |      no VIN? recover make/model from the title so it still gets valued
value     CarMax, Carvana, Cars.com, KBB  (only on survivors)
   |
score     spread = offer - (ask + recon + transport + your time)
   |
queue     dashboard, plus a phone push when a car clears the notify bar
```

## What's solid vs what needs your tuning

**Working and tested:** VIN extraction with check-digit validation, vPIC
decode (returns real trim, free, no key), mileage parsing across the four
formats sellers actually use, kill filters, spread math, the dashboard.

**Needs your numbers:** everything in `core/config.py` under deal economics.
`YOUR_TIME` is set to $400 and `DEFAULT_RECON` to $1200. Those are guesses.
Run your Charger and the Audi flip through it and see whether the spread it
reports matches what you actually cleared. That calibration is the difference
between a useful tool and a number generator.

**Will break, by design:** the selectors in `valuers.py` and `CARD_SEL` in
`ingest_facebook.py`. Every one of these sites A/B tests its funnel. When a
valuer starts returning nothing, run it with `headed=True` and watch where it
stalls. Budget an hour a month on this.

## The trim problem

No VIN means no trim, and trim is the whole spread. A 2013 Charger is a $6K
SE or a $14K R/T. The pipeline handles it in four escalating steps:

1. Regex the description. Sellers paste VINs more often than you'd expect.
2. Read the photos. Windshield plate, door jamb, window sticker.
3. Infer trim from badges and wheels, stored with a confidence score.
4. Still unknown? Haircut the offer 12% and only flag if it still clears.

Step 4 is the one that keeps you honest. A car cheap enough to profit as a
base model is worth a call regardless of what it turns out to be.

An OCR'd VIN that fails its check digit is discarded rather than used. One
misread character gives you a valid-looking VIN for a different car, which is
worse than having none.

## Alerts

The dashboard is only useful if you open it, and a good flip goes stale fast.
Set `NTFY_TOPIC` in `.env` to any hard-to-guess name, subscribe your phone to
that topic in the ntfy app, and every 30-minute run pushes a notification when
a car clears `NOTIFY_MIN_SPREAD`. Leave `NTFY_TOPIC` blank and nothing sends.

## Rate limiting

`asyncio.sleep` between every listing detail page and every valuer call.
Don't remove them. At a few cars a day nothing you do looks like abuse; at
200 requests a minute you lose the session and rebuild it from scratch.

## Not included

Manheim MMR. It's still the only number that tells you what a dealer actually
pays, and it needs a dealer license. If Metrotech has one, that integration
replaces all four scrapers with one clean API call and makes everything else
here more accurate.
