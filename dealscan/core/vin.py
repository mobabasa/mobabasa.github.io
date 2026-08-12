"""VIN extraction and decoding.

vPIC is free, keyless, and gives you the trim. It is the single highest
value call in this pipeline because trim is where the money hides.
"""
import re
import json
import urllib.request
import urllib.parse

# 17 chars, no I O Q. Word-boundary anchored so it doesn't grab a chunk
# out of a longer alphanumeric string.
VIN_RE = re.compile(r"\b([A-HJ-NPR-Z0-9]{17})\b", re.I)

TRANSLIT = {
    "A": 1, "B": 2, "C": 3, "D": 4, "E": 5, "F": 6, "G": 7, "H": 8,
    "J": 1, "K": 2, "L": 3, "M": 4, "N": 5, "P": 7, "R": 9,
    "S": 2, "T": 3, "U": 4, "V": 5, "W": 6, "X": 7, "Y": 8, "Z": 9,
}
WEIGHTS = [8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2]


def check_digit_ok(vin: str) -> bool:
    """North American VINs carry a check digit in position 9. Cheap way to
    reject OCR noise and random 17-char strings before spending an API call."""
    vin = vin.upper()
    if len(vin) != 17:
        return False
    total = 0
    for i, ch in enumerate(vin):
        if ch.isdigit():
            v = int(ch)
        elif ch in TRANSLIT:
            v = TRANSLIT[ch]
        else:
            return False
        total += v * WEIGHTS[i]
    rem = total % 11
    expected = "X" if rem == 10 else str(rem)
    return vin[8] == expected


def extract(text: str) -> str | None:
    """Pull a plausible VIN out of listing text. Sellers paste them more
    often than you'd think, usually at the bottom."""
    if not text:
        return None
    for cand in VIN_RE.findall(text.replace("-", "").replace(" ", "")):
        if check_digit_ok(cand):
            return cand.upper()
    # Fall back to any 17-char match even if the check digit fails, since
    # sellers typo VINs constantly. Flag it as low confidence upstream.
    m = VIN_RE.search(text)
    return m.group(1).upper() if m else None


def decode(vin: str) -> dict | None:
    """NHTSA vPIC. No key, no rate limit worth worrying about, free forever."""
    url = ("https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVinValues/"
           f"{urllib.parse.quote(vin)}?format=json")
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            data = json.load(r)
    except Exception:
        return None
    if not data.get("Results"):
        return None
    d = data["Results"][0]
    if not d.get("Make"):
        return None
    trim = d.get("Trim") or d.get("Series") or ""
    return {
        "year": int(d["ModelYear"]) if d.get("ModelYear", "").isdigit() else None,
        "make": (d.get("Make") or "").title(),
        "model": d.get("Model") or "",
        "trim": trim,
        "cylinders": d.get("EngineCylinders"),
        "displacement": d.get("DisplacementL"),
        "body": d.get("BodyClass"),
        "drive": d.get("DriveType"),
        "fuel": d.get("FuelTypePrimary"),
        "plant": d.get("PlantCountry"),
    }


YEAR_RE = re.compile(r"\b(19[89]\d|20[0-4]\d)\b")
MILE_RE = re.compile(
    r"(\d{1,3}(?:,\d{3})|\d{4,6})\s*(?:k\b|km\b|miles|mile|mi\b)|"
    r"\b(\d{2,3})\s*k\s*(?:miles|mi)?\b", re.I)


def guess_mileage(text: str) -> int | None:
    """Sellers write mileage six different ways. Handle the common four."""
    if not text:
        return None
    m = MILE_RE.search(text)
    if not m:
        return None
    if m.group(2):                       # "140k"
        return int(m.group(2)) * 1000
    raw = m.group(1).replace(",", "")
    n = int(raw)
    if n < 1000:                         # "140k miles" caught by group 1
        n *= 1000
    return n if 1000 <= n <= 500000 else None


def guess_year(text: str) -> int | None:
    m = YEAR_RE.search(text or "")
    return int(m.group(1)) if m else None
