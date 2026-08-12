"""Push a phone alert when a car clears the bar.

The dashboard only works if you remember to open it. A flip worth calling on
shows up, sits in the queue, and goes stale while the seller takes the first
cash offer that knocks on the door. The whole point of scanning every 30
minutes is lost if the human loop is "check the site sometime today."

This sends a phone notification the moment the pipeline queues something above
a spread threshold, so the tool reaches out instead of waiting to be checked.

Default transport is ntfy.sh: no account, no key, no SDK. Subscribe your
phone to a topic in the ntfy app and set NTFY_TOPIC. Everything degrades
gracefully: no topic configured means no notification and no error, same as
the other optional keys.
"""
import json
import urllib.request

from . import config as cfg


def _post(title: str, body: str, url: str, tag: str = "money_with_wings",
          click: str | None = None) -> bool:
    headers = {
        "Title": title,
        "Tags": tag,
        "Priority": "high",
    }
    if click:
        headers["Click"] = click
    req = urllib.request.Request(url, data=body.encode("utf-8"),
                                 headers=headers, method="POST")
    try:
        urllib.request.urlopen(req, timeout=15)
        return True
    except Exception as e:
        print(f"  notify failed: {e}")
        return False


def flag(listing: dict) -> bool:
    """Alert on one queued car. Returns False and does nothing when
    notifications are not configured, so callers never have to guard."""
    if not cfg.NTFY_TOPIC:
        return False

    url = f"{cfg.NTFY_SERVER.rstrip('/')}/{cfg.NTFY_TOPIC}"
    ymm = " ".join(str(listing.get(k) or "").strip()
                   for k in ("year", "make", "model", "trim")).strip()
    ymm = " ".join(ymm.split()) or "Unknown vehicle"
    spread = listing.get("spread") or 0
    ask = listing.get("ask") or 0
    floor = listing.get("floor_offer") or 0

    title = f"${spread:,} spread: {ymm}"
    body = (f"Ask ${ask:,}  |  Offer ${floor:,}  |  Spread ${spread:,}\n"
            f"{listing.get('url') or ''}")
    return _post(title, body, url, click=listing.get("url"))


def summary(queued: list[dict]) -> bool:
    """One roll-up alert for a batch, worth using when a single run queues
    several cars and you don't want a burst of separate buzzes."""
    if not cfg.NTFY_TOPIC or not queued:
        return False
    url = f"{cfg.NTFY_SERVER.rstrip('/')}/{cfg.NTFY_TOPIC}"
    top = max(queued, key=lambda d: d.get("spread") or 0)
    n = len(queued)
    title = f"{n} car{'s' if n != 1 else ''} to review"
    lines = []
    for d in sorted(queued, key=lambda d: -(d.get("spread") or 0))[:5]:
        ymm = " ".join(str(d.get(k) or "") for k in ("year", "make", "model"))
        lines.append(f"${(d.get('spread') or 0):,}  {' '.join(ymm.split())}")
    body = "\n".join(lines)
    return _post(title, body, url, click=top.get("url"))
