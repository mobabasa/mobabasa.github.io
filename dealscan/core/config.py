"""Configuration. Copy .env.example to .env and fill in what you have."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "dealscan.db"
SESSION_DIR = ROOT / ".sessions"  # persistent browser profiles, gitignored

# --- Credentials -------------------------------------------------------
# eBay: developer.ebay.com -> Application Keysets (free)
EBAY_CLIENT_ID = os.getenv("EBAY_CLIENT_ID", "")
EBAY_CLIENT_SECRET = os.getenv("EBAY_CLIENT_SECRET", "")

# Anthropic: console.anthropic.com (for reading VINs off listing photos)
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")

# VinAudit: data.vinaudit.com, free developer account
VINAUDIT_KEY = os.getenv("VINAUDIT_KEY", "")

# Push alerts via ntfy.sh. Subscribe a topic in the ntfy phone app and put
# the same topic name here. Leave NTFY_TOPIC empty to disable notifications
# entirely; the pipeline just skips them. Self-hosters can point NTFY_SERVER
# at their own instance.
NTFY_TOPIC = os.getenv("NTFY_TOPIC", "")
NTFY_SERVER = os.getenv("NTFY_SERVER", "https://ntfy.sh")

# --- Search scope ------------------------------------------------------
ZIP = "48167"          # Northville
RADIUS_MILES = 100
MIN_YEAR = 2008
MAX_ASK = 25000
MIN_ASK = 1500         # below this it's usually a parts car or a scam

# --- Deal economics ----------------------------------------------------
# Tune these against your actual Charger and Audi numbers.
DEFAULT_RECON = 1200        # average money into a car before resale
TRANSPORT = 150             # tow or gas to go get it
YOUR_TIME = 400             # what a flip costs you in hours, priced honestly
MIN_SPREAD = 1800           # don't wake me up for less
MIN_SPREAD_PCT = 0.18       # and it has to be worth it proportionally

# A car has to clear MIN_SPREAD to be queued at all; NOTIFY_MIN_SPREAD is the
# higher bar for pushing a phone alert, so routine queue fodder doesn't buzz
# your pocket but a genuinely good one does. Set equal to MIN_SPREAD to be
# alerted on everything that queues.
NOTIFY_MIN_SPREAD = 2500

# --- Kill filters ------------------------------------------------------
# CarMax and Carvana won't buy branded titles at all, so these are dead
# on arrival no matter how cheap they look.
TITLE_KILL = [
    "salvage", "rebuilt", "rebuild", "branded", "flood", "lemon",
    "junk", "parts only", "no title", "bill of sale only", "scrap",
    "bonded title", "mechanic lien", "mechanics lien",
]

# Phrases that mean the seller knows it's broken. Not always a kill,
# but they push the recon estimate up hard.
TROUBLE_WORDS = {
    "blown": 3000, "bad engine": 3000, "engine knock": 3000,
    "bad trans": 2500, "transmission slip": 2000, "no start": 1500,
    "needs work": 800, "check engine": 500, "as is": 300,
    "rust": 700, "frame rust": 2000, "overheat": 1200,
    "head gasket": 2000, "misfire": 600, "no reverse": 2200,
}
