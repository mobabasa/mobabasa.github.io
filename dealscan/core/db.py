"""SQLite store. One table for listings, one for valuations."""
import sqlite3
import json
from contextlib import contextmanager
from .config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS listings (
    id            INTEGER PRIMARY KEY,
    source        TEXT NOT NULL,          -- facebook | ebay
    source_id     TEXT NOT NULL,
    url           TEXT,
    title         TEXT,
    description   TEXT,
    ask           INTEGER,
    mileage       INTEGER,
    year          INTEGER,
    make          TEXT,
    model         TEXT,
    trim          TEXT,
    trim_source   TEXT,                   -- vin | vision | listing | unknown
    trim_conf     REAL DEFAULT 0.0,
    vin           TEXT,
    vin_source    TEXT,                   -- description | photo | seller
    location      TEXT,
    photos        TEXT,                   -- json list of urls
    posted_at     TEXT,
    seen_at       TEXT DEFAULT CURRENT_TIMESTAMP,
    stage         TEXT DEFAULT 'new',     -- new|killed|screened|valued|queued|done
    kill_reason   TEXT,
    recon_est     INTEGER DEFAULT 0,
    floor_offer   INTEGER,                -- best real cash offer found
    ceiling       INTEGER,                -- retail comp
    spread        INTEGER,
    verdict       TEXT,                   -- pursue | pass | bought
    notes         TEXT,
    UNIQUE(source, source_id)
);

CREATE TABLE IF NOT EXISTS valuations (
    id          INTEGER PRIMARY KEY,
    listing_id  INTEGER NOT NULL REFERENCES listings(id) ON DELETE CASCADE,
    provider    TEXT NOT NULL,      -- carmax|carvana|kbb|carsdotcom|cargurus
    kind        TEXT NOT NULL,      -- cash_offer|trade_in|private_party|retail
    low         INTEGER,
    value       INTEGER,
    high        INTEGER,
    binding     INTEGER DEFAULT 0,  -- 1 for real offers (CarMax/Carvana)
    raw         TEXT,
    fetched_at  TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(listing_id, provider, kind)
);

CREATE INDEX IF NOT EXISTS idx_stage ON listings(stage);
CREATE INDEX IF NOT EXISTS idx_spread ON listings(spread DESC);
"""


@contextmanager
def conn():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    try:
        yield c
        c.commit()
    finally:
        c.close()


def init():
    with conn() as c:
        c.executescript(SCHEMA)


def upsert_listing(row: dict) -> int | None:
    """Insert a listing. Returns id, or None if we've seen it before."""
    if isinstance(row.get("photos"), list):
        row["photos"] = json.dumps(row["photos"])
    cols = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    with conn() as c:
        cur = c.execute(
            f"INSERT OR IGNORE INTO listings ({cols}) VALUES ({marks})",
            list(row.values()),
        )
        if cur.rowcount == 0:
            return None
        return cur.lastrowid


def update(listing_id: int, **fields):
    sets = ", ".join(f"{k} = ?" for k in fields)
    with conn() as c:
        c.execute(
            f"UPDATE listings SET {sets} WHERE id = ?",
            [*fields.values(), listing_id],
        )


def save_valuation(listing_id: int, provider: str, kind: str,
                   value: int, low=None, high=None, binding=False, raw=None):
    with conn() as c:
        c.execute(
            """INSERT OR REPLACE INTO valuations
               (listing_id, provider, kind, low, value, high, binding, raw)
               VALUES (?,?,?,?,?,?,?,?)""",
            (listing_id, provider, kind, low, value, high,
             1 if binding else 0, json.dumps(raw) if raw else None),
        )


def by_stage(stage: str, limit=200):
    with conn() as c:
        return c.execute(
            "SELECT * FROM listings WHERE stage = ? ORDER BY spread DESC, seen_at DESC LIMIT ?",
            (stage, limit),
        ).fetchall()


def valuations_for(listing_id: int):
    with conn() as c:
        return c.execute(
            "SELECT * FROM valuations WHERE listing_id = ? ORDER BY binding DESC, value DESC",
            (listing_id,),
        ).fetchall()


def counts():
    with conn() as c:
        rows = c.execute(
            "SELECT stage, COUNT(*) n FROM listings GROUP BY stage"
        ).fetchall()
    return {r["stage"]: r["n"] for r in rows}
