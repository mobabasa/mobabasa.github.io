"""Read VINs and trim off listing photos.

This is where the AI layer actually earns its cost. Flagging "good deals"
from a price alone is something a SQL query does for free. Recovering a
VIN from a windshield photo is not.

VINs are visible in three common places in Marketplace photos:
  - through the windshield on the driver-side dash plate
  - the door jamb sticker when someone photographs the door open
  - the window sticker or paperwork on used-dealer listings
"""
import base64
import json
import urllib.request

from . import config as cfg
from .vin import check_digit_ok

API = "https://api.anthropic.com/v1/messages"

VIN_PROMPT = """Look at these photos of a car for sale.

1. Find a VIN if one is visible: windshield dash plate, door jamb sticker,
   window sticker, or paperwork. Return the 17 characters exactly. Do not
   guess characters you cannot read.
2. Identify the trim from visible badges, wheels, exhaust, grille, and
   interior. Be specific (for example "R/T" not just "Charger").

Return only JSON, no other text:
{"vin": "..." or null, "vin_confidence": 0.0-1.0,
 "trim": "..." or null, "trim_confidence": 0.0-1.0,
 "evidence": "what you actually saw"}"""


def _fetch_image(url: str) -> tuple[str, str] | None:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=20) as r:
            data = r.read()
            ctype = r.headers.get("Content-Type", "image/jpeg").split(";")[0]
        if len(data) > 4_500_000:
            return None
        return base64.b64encode(data).decode(), ctype
    except Exception:
        return None


def read_photos(photo_urls: list[str], max_images: int = 6) -> dict | None:
    """Send up to a handful of photos and ask for VIN plus trim."""
    if not cfg.ANTHROPIC_API_KEY:
        return None

    content = []
    for url in photo_urls[:max_images]:
        got = _fetch_image(url)
        if not got:
            continue
        b64, ctype = got
        content.append({
            "type": "image",
            "source": {"type": "base64", "media_type": ctype, "data": b64},
        })
    if not content:
        return None
    content.append({"type": "text", "text": VIN_PROMPT})

    body = json.dumps({
        "model": "claude-sonnet-4-6",
        "max_tokens": 1000,
        "messages": [{"role": "user", "content": content}],
    }).encode()

    req = urllib.request.Request(API, data=body, headers={
        "x-api-key": cfg.ANTHROPIC_API_KEY,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            data = json.load(r)
    except Exception as e:
        print(f"  vision failed: {e}")
        return None

    text = "".join(b.get("text", "") for b in data.get("content", [])
                   if b.get("type") == "text")
    text = text.replace("```json", "").replace("```", "").strip()
    try:
        out = json.loads(text)
    except json.JSONDecodeError:
        return None

    # Never trust an OCR'd VIN that fails its own check digit. One
    # misread character produces a valid-looking string for a different
    # car entirely, and that is worse than having no VIN at all.
    v = (out.get("vin") or "").upper().strip()
    if v and not check_digit_ok(v):
        out["vin"] = None
        out["vin_confidence"] = 0.0
        out["evidence"] = (out.get("evidence") or "") + " [rejected: bad check digit]"
    return out
