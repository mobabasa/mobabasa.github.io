"""Review dashboard.

    ./venv/bin/uvicorn app:app --host 0.0.0.0 --port 8080

Then point your existing Cloudflare Tunnel at :8080 and it's on your phone.
"""
import json
from pathlib import Path

from fastapi import FastAPI, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from starlette.requests import Request

from core import db, config as cfg

app = FastAPI(title="dealscan")
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))


def _prep(rows):
    out = []
    for r in rows:
        d = dict(r)
        d["photos"] = json.loads(d["photos"]) if d.get("photos") else []
        d["thumb"] = d["photos"][0] if d["photos"] else None
        d["valuations"] = [dict(v) for v in db.valuations_for(d["id"])]
        cost = (d.get("ask") or 0) + (d.get("recon_est") or 0) \
            + cfg.TRANSPORT + cfg.YOUR_TIME
        d["total_cost"] = cost
        floor = d.get("floor_offer") or 0
        # Bar geometry: everything scales against the offer, so the gold
        # band is literally the margin.
        span = max(floor, cost, 1)
        d["bar_ask"] = round(100 * (d.get("ask") or 0) / span, 1)
        d["bar_cost"] = round(100 * cost / span, 1)
        d["bar_offer"] = round(100 * floor / span, 1)
        d["margin_pct"] = round(100 * (floor - cost) / cost, 1) if cost else 0
        d["binding"] = any(v["binding"] for v in d["valuations"])
        out.append(d)
    return out


@app.get("/", response_class=HTMLResponse)
def index(request: Request, stage: str = "queued"):
    rows = _prep(db.by_stage(stage, limit=150))
    return templates.TemplateResponse(request, "index.html", {
        "rows": rows,
        "stage": stage,
        "counts": db.counts(),
        "min_spread": cfg.MIN_SPREAD,
    })


@app.post("/verdict/{listing_id}")
def verdict(listing_id: int, value: str = Form(...), stage: str = Form("queued")):
    db.update(listing_id, verdict=value,
              stage="done" if value in ("pass", "bought") else "queued")
    return RedirectResponse(f"/?stage={stage}", status_code=303)


@app.post("/note/{listing_id}")
def note(listing_id: int, text: str = Form(""), stage: str = Form("queued")):
    db.update(listing_id, notes=text)
    return RedirectResponse(f"/?stage={stage}", status_code=303)
