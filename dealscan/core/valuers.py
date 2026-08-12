"""Tier 2: pull numbers off the public consumer valuation flows.

Run this only on listings that survived tier 1. Four browser sessions per
car is expensive; you cannot afford it on 400 listings a day and you don't
need to.

Priority order matters:
  CarMax, Carvana  -> real cash offers. Binding. This is your floor and
                      your exit. Trust these over everything else.
  Cars.com         -> Black Book backed, so it's wholesale-anchored.
  KBB              -> trade-in range, your dealer-buy proxy.
  CarGurus         -> IMV, useful for pricing the resale, not the buy.

Each valuer returns a dict or None. The selectors are the fragile part;
every site A/B tests its funnel. When one breaks, run with headed=True
and watch where it stalls.
"""
import asyncio
import random
import re

from playwright.async_api import async_playwright
from . import config as cfg, db

MONEY = re.compile(r"\$\s?([\d,]{3,9})")


def _money(text: str) -> int | None:
    m = MONEY.search(text or "")
    return int(m.group(1).replace(",", "")) if m else None


def _all_money(text: str) -> list[int]:
    return [int(x.replace(",", "")) for x in MONEY.findall(text or "")]


async def _ctx(pw, name: str, headed=False):
    cfg.SESSION_DIR.mkdir(exist_ok=True)
    return await pw.chromium.launch_persistent_context(
        user_data_dir=str(cfg.SESSION_DIR / name),
        headless=not headed,
        viewport={"width": 1300, "height": 950},
        user_agent=("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/122.0 Safari/537.36"),
        args=["--disable-blink-features=AutomationControlled"],
    )


async def carmax(page, vin: str, mileage: int, zipcode: str = cfg.ZIP):
    """CarMax gives a real written offer. Binding, and good for 7 days."""
    await page.goto("https://www.carmax.com/sell-my-car",
                    wait_until="domcontentloaded")
    await page.wait_for_timeout(2000)
    try:
        await page.fill('input[name*="vin" i], input[placeholder*="VIN" i]', vin)
        await page.fill('input[name*="mile" i], input[placeholder*="mile" i]',
                        str(mileage))
        await page.click('button[type="submit"], button:has-text("Get")')
        await page.wait_for_timeout(6000)
        body = await page.inner_text("body")
        vals = [v for v in _all_money(body) if 500 < v < 200000]
        return {"provider": "carmax", "kind": "cash_offer",
                "value": max(vals) if vals else None, "binding": True}
    except Exception as e:
        return {"provider": "carmax", "error": str(e)[:200]}


async def carvana(page, vin: str, mileage: int):
    """Carvana's offer flow. Also a real number you can actually take."""
    await page.goto("https://www.carvana.com/sell-my-car",
                    wait_until="domcontentloaded")
    await page.wait_for_timeout(2000)
    try:
        await page.fill('input[placeholder*="VIN" i], input[name*="vin" i]', vin)
        await page.keyboard.press("Enter")
        await page.wait_for_timeout(3000)
        mi = await page.query_selector('input[name*="mile" i], input[placeholder*="mile" i]')
        if mi:
            await mi.fill(str(mileage))
            await page.keyboard.press("Enter")
        await page.wait_for_timeout(6000)
        body = await page.inner_text("body")
        vals = [v for v in _all_money(body) if 500 < v < 200000]
        return {"provider": "carvana", "kind": "cash_offer",
                "value": max(vals) if vals else None, "binding": True}
    except Exception as e:
        return {"provider": "carvana", "error": str(e)[:200]}


async def kbb(page, year, make, model, trim, mileage, zipcode=cfg.ZIP):
    """KBB trade-in range. Your dealer-buy proxy when you have no VIN,
    since the KBB flow accepts year/make/model/trim directly."""
    slug = f"{make}/{model}/{year}".lower().replace(" ", "-")
    url = (f"https://www.kbb.com/{slug}/?mileage={mileage}"
           f"&condition=good&zipcode={zipcode}&pricetype=trade-in")
    try:
        await page.goto(url, wait_until="domcontentloaded")
        await page.wait_for_timeout(5000)
        body = await page.inner_text("body")
        vals = sorted(v for v in _all_money(body) if 500 < v < 200000)
        if not vals:
            return {"provider": "kbb", "error": "no values found"}
        return {"provider": "kbb", "kind": "trade_in",
                "low": vals[0], "value": vals[len(vals) // 2],
                "high": vals[-1], "binding": False}
    except Exception as e:
        return {"provider": "kbb", "error": str(e)[:200]}


async def carsdotcom(page, vin, mileage, zipcode=cfg.ZIP):
    """Cars.com runs on Black Book, so this is the closest thing to a real
    wholesale number you can get without a subscription."""
    try:
        await page.goto("https://www.cars.com/sell/", wait_until="domcontentloaded")
        await page.wait_for_timeout(2500)
        await page.fill('input[name*="vin" i], input[placeholder*="VIN" i]', vin)
        await page.click('button:has-text("Get"), button[type="submit"]')
        await page.wait_for_timeout(5000)
        mi = await page.query_selector('input[name*="mile" i]')
        if mi:
            await mi.fill(str(mileage))
            await page.keyboard.press("Enter")
            await page.wait_for_timeout(5000)
        body = await page.inner_text("body")
        vals = [v for v in _all_money(body) if 500 < v < 200000]
        return {"provider": "carsdotcom", "kind": "trade_in",
                "value": max(vals) if vals else None, "binding": False}
    except Exception as e:
        return {"provider": "carsdotcom", "error": str(e)[:200]}


async def value_listing(listing: dict, headed=False) -> dict:
    """Run every valuer that has enough input, return what came back."""
    vin = listing.get("vin")
    mileage = listing.get("mileage") or 100000
    results = []

    async with async_playwright() as pw:
        ctx = await _ctx(pw, "valuers", headed=headed)
        page = await ctx.new_page()

        if vin:
            for fn in (carmax, carvana, carsdotcom):
                results.append(await fn(page, vin, mileage))
                await asyncio.sleep(random.uniform(3, 6))

        if all(listing.get(k) for k in ("year", "make", "model")):
            results.append(await kbb(page, listing["year"], listing["make"],
                                     listing["model"], listing.get("trim"),
                                     mileage))
        await ctx.close()

    for r in results:
        if r.get("value"):
            db.save_valuation(listing["id"], r["provider"], r["kind"],
                              r["value"], r.get("low"), r.get("high"),
                              r.get("binding", False), r)

    binding = [r["value"] for r in results
               if r.get("binding") and r.get("value")]
    anyval = [r["value"] for r in results if r.get("value")]

    return {
        "results": results,
        # Trust a real offer if you got one. Otherwise take the most
        # conservative estimate on the board.
        "floor_offer": max(binding) if binding else (min(anyval) if anyval else None),
        "ceiling": max(anyval) if anyval else None,
    }
