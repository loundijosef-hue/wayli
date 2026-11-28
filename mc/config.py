from pathlib import Path
import json
import os
import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

CONFIG_PATH = ROOT / "config" / "accounts.yaml"
BALANCES_PATH = ROOT / "state" / "balances.json"   # written by /balance commands
DB_PATH = ROOT / "data" / "journal.db"

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "change-me")


def load_config() -> dict:
    with open(CONFIG_PATH) as f:
        cfg = yaml.safe_load(f)
    # live balances from Telegram /balance override the yaml values
    try:
        live = json.loads(BALANCES_PATH.read_text())
    except Exception:
        live = {}
    for a in cfg["accounts"]:
        b = live.get(a["id"])
        if b:
            a["balance"] = b.get("balance", a["balance"])
            a["day_start"] = b.get("day_start", a.get("day_start", a["balance"]))
            a["peak"] = max(b.get("peak", a.get("peak", a["balance"])), a.get("peak", 0))
    return cfg
