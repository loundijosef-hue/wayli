"""Economic calendar: blackout guard + surprise scoring (-1 / 0 / +1 for gold)."""
from datetime import datetime, timedelta, timezone
import httpx

CALENDAR_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"

# Sign for GOLD when actual comes in ABOVE forecast.
# Strong growth / hot inflation → hawkish Fed → real yields & USD up → gold down.
SURPRISE_SIGN = {
    "CPI": -1, "Core CPI": -1, "PPI": -1, "Core PPI": -1,
    "PCE": -1, "Core PCE": -1,
    "Non-Farm": -1, "NFP": -1, "Retail Sales": -1,
    "ISM": -1, "PMI": -1, "GDP": -1, "Industrial Production": -1,
    "Unemployment Rate": +1, "Unemployment Claims": +1, "Jobless Claims": +1,
}

# Weight: how much each release moves gold
WEIGHT = {"NFP": 3, "Non-Farm": 3, "CPI": 3, "Core CPI": 3, "Core PCE": 2, "PCE": 2,
          "ISM": 2, "Retail Sales": 2, "PPI": 1.5, "GDP": 1.5, "PMI": 1,
          "Industrial Production": 1, "Unemployment Rate": 2, "Unemployment Claims": 1}


def _match(title: str, table: dict):
    best = None
    for key in table:
        if key.lower() in title.lower() and (best is None or len(key) > len(best)):
            best = key
    return best


def score_release(title: str, actual: float, forecast: float, tolerance: float = 0.0) -> dict:
    """Returns gold score (-1/0/+1) and weight for one release."""
    key = _match(title, SURPRISE_SIGN)
    if key is None:
        return {"title": title, "score": 0, "weight": 0, "note": "not tracked"}
    diff = actual - forecast
    if abs(diff) <= tolerance:
        s = 0
    else:
        s = SURPRISE_SIGN[key] * (1 if diff > 0 else -1)
    return {"title": title, "score": s, "weight": WEIGHT.get(key, 1), "surprise": diff}


_CACHE = {"t": 0.0, "events": None}


def fetch_calendar(max_age_s: int = 900) -> list[dict]:
    """Cached for 15 min: the feed blocks clients that ask too often (the job loops every 30 s)."""
    import time
    if _CACHE["events"] is not None and time.time() - _CACHE["t"] < max_age_s:
        return [dict(e) for e in _CACHE["events"]]
    r = httpx.get(CALENDAR_URL, timeout=10)
    r.raise_for_status()
    events = []
    for e in r.json():
        if e.get("country") != "USD":
            continue
        e["dt"] = datetime.fromisoformat(e["date"]).astimezone(timezone.utc)
        events.append(e)
    _CACHE["t"], _CACHE["events"] = time.time(), events
    return [dict(e) for e in events]


def high_impact(events: list[dict]) -> list[dict]:
    return [e for e in events if e.get("impact") == "High"]


def in_blackout(events: list[dict], minutes: int, now: datetime | None = None):
    """Returns the blocking event if `now` is within ±minutes of a high-impact USD release."""
    now = now or datetime.now(timezone.utc)
    win = timedelta(minutes=minutes)
    for e in high_impact(events):
        if abs(e["dt"] - now) <= win:
            return e
    return None


def next_high_impact(events: list[dict], now: datetime | None = None):
    now = now or datetime.now(timezone.utc)
    upcoming = [e for e in high_impact(events) if e["dt"] > now]
    return min(upcoming, key=lambda e: e["dt"]) if upcoming else None


def market_reaction_score(event: dict, minutes: int = 15) -> dict | None:
    """Score a release by how the market actually reacted (no 'actual' figure needed).

    Uses the dollar (DXY) move from 1 min before to `minutes` after the release:
    dollar up = hawkish read = bearish gold (−1), dollar down = +1, tiny move = 0.
    """
    import yfinance as yf
    h = yf.Ticker("DX-Y.NYB").history(period="7d", interval="1m")
    if h.empty:
        return None
    h.index = h.index.tz_convert("UTC")
    t0 = event["dt"]
    before = h[h.index <= t0 - timedelta(minutes=1)]
    after = h[h.index <= t0 + timedelta(minutes=minutes)]
    if before.empty or after.empty or after.index[-1] < t0 + timedelta(minutes=minutes - 3):
        return None
    chg = (after["Close"].iloc[-1] / before["Close"].iloc[-1] - 1) * 100
    score = 0 if abs(chg) < 0.05 else (-1 if chg > 0 else 1)
    key = _match(event["title"], WEIGHT)
    return {"title": event["title"], "score": score, "weight": WEIGHT.get(key, 1) if key else 1,
            "dxy_reaction_pct": chg}
