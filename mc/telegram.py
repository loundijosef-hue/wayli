import time
import httpx
from .config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID


def send(text: str, retries: int = 3) -> bool:
    """Send a Telegram message. Retries on network errors; never raises."""
    if not (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID):
        print("[telegram not configured]\n" + text)
        return False
    for attempt in range(retries):
        try:
            r = httpx.post(
                f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                json={"chat_id": TELEGRAM_CHAT_ID, "text": text, "parse_mode": "HTML",
                      "disable_web_page_preview": True},
                timeout=30,
            )
            if r.is_success:
                return True
            print(f"[telegram] HTTP {r.status_code}: {r.text[:200]}")
        except httpx.HTTPError as e:
            print(f"[telegram] attempt {attempt + 1} failed: {e}")
        time.sleep(2 * (attempt + 1))
    return False
