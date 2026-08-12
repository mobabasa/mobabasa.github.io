"""eBay Motors ingest via the Browse API.

This is the legitimate, keyed, no-drama source. Get your keyset at
developer.ebay.com -> Application Keysets. You need the Client ID and
Client Secret; the client-credentials flow below handles the rest.
"""
import base64
import json
import time
import urllib.request
import urllib.parse

from . import config as cfg
from . import db, vin as vinmod, screen

TOKEN_URL = "https://api.ebay.com/identity/v1/oauth2/token"
BROWSE_URL = "https://api.ebay.com/buy/browse/v1/item_summary/search"
CARS_CATEGORY = "6001"          # eBay Motors > Cars & Trucks

_token = {"value": None, "expires": 0}


def _get_token() -> str:
    if _token["value"] and time.time() < _token["expires"] - 60:
        return _token["value"]
    if not cfg.EBAY_CLIENT_ID:
        raise RuntimeError("Set EBAY_CLIENT_ID and EBAY_CLIENT_SECRET first.")

    creds = base64.b64encode(
        f"{cfg.EBAY_CLIENT_ID}:{cfg.EBAY_CLIENT_SECRET}".encode()).decode()
    body = urllib.parse.urlencode({
        "grant_type": "client_credentials",
        "scope": "https://api.ebay.com/oauth/api_scope",
    }).encode()
    req = urllib.request.Request(TOKEN_URL, data=body, headers={
        "Authorization": f"Basic {creds}",
        "Content-Type": "application/x-www-form-urlencoded",
    })
    with urllib.request.urlopen(req, timeout=20) as r:
        d = json.load(r)
    _token["value"] = d["access_token"]
    _token["expires"] = time.time() + int(d.get("expires_in", 7200))
    return _token["value"]


def search(query: str = "", limit: int = 200) -> list[dict]:
    """Pull local Motors listings. Filtered to a radius around your ZIP so
    you're not scoring cars in Arizona."""
    token = _get_token()
    out, offset = [], 0

    while offset < limit:
        params = {
            "category_ids": CARS_CATEGORY,
            "limit": str(min(200, limit - offset)),
            "offset": str(offset),
            "filter": (f"price:[{cfg.MIN_ASK}..{cfg.MAX_ASK}],"
                       "priceCurrency:USD,"
                       "buyingOptions:{FIXED_PRICE|AUCTION}"),
            "sort": "newlyListed",
        }
        if query:
            params["q"] = query

        req = urllib.request.Request(
            f"{BROWSE_URL}?{urllib.parse.urlencode(params)}",
            headers={
                "Authorization": f"Bearer {token}",
                "X-EBAY-C-MARKETPLACE-ID": "EBAY_US",
                "X-EBAY-C-ENDUSERCTX":
                    f"contextualLocation=country=US,zip={cfg.ZIP}",
            })
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.load(r)
        except urllib.error.HTTPError as e:
            print(f"  ebay error {e.code}: {e.read()[:300].decode(errors='ignore')}")
            break

        items = data.get("itemSummaries") or []
        if not items:
            break
        out.extend(items)
        offset += len(items)
        if len(items) < 200:
            break

    return out


def normalize(item: dict) -> dict:
    """eBay Motors puts year/make/model in structured fields when the
    seller filled them in, and in the title when they didn't."""
    title = item.get("title", "")
    price = item.get("price", {}).get("value")
    ask = int(float(price)) if price else None

    specs = {a.get("name", "").lower(): a.get("value")
             for a in (item.get("localizedAspects") or [])}

    year = specs.get("year") or vinmod.guess_year(title)
    miles = specs.get("mileage")
    mileage = None
    if miles:
        digits = "".join(ch for ch in str(miles) if ch.isdigit())
        mileage = int(digits) if digits else None
    mileage = mileage or vinmod.guess_mileage(title)

    loc = item.get("itemLocation") or {}
    imgs = [i["imageUrl"] for i in (item.get("additionalImages") or [])
            if i.get("imageUrl")]
    if item.get("image", {}).get("imageUrl"):
        imgs.insert(0, item["image"]["imageUrl"])

    return {
        "source": "ebay",
        "source_id": item.get("itemId", ""),
        "url": item.get("itemWebUrl"),
        "title": title,
        "description": item.get("shortDescription") or "",
        "ask": ask,
        "year": int(year) if str(year).isdigit() else None,
        "make": specs.get("make"),
        "model": specs.get("model"),
        "trim": specs.get("trim"),
        "trim_source": "listing" if specs.get("trim") else "unknown",
        "mileage": mileage,
        "location": f"{loc.get('city','')}, {loc.get('stateOrProvince','')}".strip(", "),
        "photos": imgs[:12],
    }


def run(query: str = "") -> int:
    db.init()
    raw = search(query)
    added = 0
    for item in raw:
        row = normalize(item)
        if not row["source_id"]:
            continue
        reason = screen.kill_check(row)
        recon, _ = screen.estimate_recon(row)
        row["recon_est"] = recon
        row["stage"] = "killed" if reason else "screened"
        row["kill_reason"] = reason
        if db.upsert_listing(row):
            added += 1
    print(f"ebay: {len(raw)} seen, {added} new")
    return added


if __name__ == "__main__":
    run()
