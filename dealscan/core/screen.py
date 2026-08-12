"""Tier 1: cheap screening that runs on every listing.

The whole point is to never spin up a browser for a car that was dead on
arrival. Branded titles are an instant kill because CarMax and Carvana
won't buy them at any price, which removes your exit.
"""
import re
from . import config as cfg


def kill_check(listing: dict) -> str | None:
    """Return a kill reason, or None if it survives."""
    blob = " ".join(str(listing.get(k) or "") for k in
                    ("title", "description", "title_status")).lower()

    for word in cfg.TITLE_KILL:
        if word in blob:
            return f"title: {word}"

    ask = listing.get("ask")
    if ask is None:
        return "no price"
    if ask < cfg.MIN_ASK:
        return f"ask ${ask} below floor"
    if ask > cfg.MAX_ASK:
        return f"ask ${ask} above ceiling"

    year = listing.get("year")
    if year and year < cfg.MIN_YEAR:
        return f"{year} too old"

    miles = listing.get("mileage")
    if miles and miles > 220000:
        return f"{miles:,} miles"

    # Obvious scrap and non-cars that slip through vehicle categories
    if re.search(r"\b(parts car|shell|no engine|no motor|rolling chassis|"
                 r"project only|does not run|doesn'?t run)\b", blob):
        return "not a running car"

    return None


def estimate_recon(listing: dict) -> int:
    """Read the seller's own words and price the damage. Sellers describe
    problems honestly more often than they describe them completely, so
    treat this as a floor, not a total."""
    blob = " ".join(str(listing.get(k) or "") for k in
                    ("title", "description")).lower()
    recon = cfg.DEFAULT_RECON
    hits = []
    for phrase, cost in cfg.TROUBLE_WORDS.items():
        if phrase in blob:
            recon += cost
            hits.append(phrase)
    return recon, hits


def score(ask: int, floor_offer: int, recon: int) -> dict:
    """Spread is what a dealer or Carvana hands you, minus everything it
    costs to get there. floor_offer should be a real cash offer, not a
    book estimate, or this number is fiction."""
    costs = ask + recon + cfg.TRANSPORT + cfg.YOUR_TIME
    spread = floor_offer - costs
    pct = spread / costs if costs else 0
    return {
        "spread": int(spread),
        "pct": round(pct, 3),
        "total_cost": int(costs),
        "worth_it": spread >= cfg.MIN_SPREAD and pct >= cfg.MIN_SPREAD_PCT,
    }


def worst_case_trim_value(candidates: list[int]) -> int | None:
    """When trim is unknown, value the car as the cheapest trim it could be.
    A car that still profits as a base model is worth a phone call no
    matter what it turns out to be. This is the honest way to handle the
    no-VIN listings rather than guessing high and getting burned."""
    vals = [v for v in candidates if v]
    return min(vals) if vals else None
