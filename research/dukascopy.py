"""Download Dukascopy XAUUSD 1-minute candles (bid, with tick volume) and build 15m bars.
Run: python -m research.dukascopy 2024-01-01 2026-11-28
Cache: data/dukascopy/YYYY-MM-DD.bin (raw decompressed 1m records)."""
import lzma
import struct
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "data" / "dukascopy"
URL = "https://datafeed.dukascopy.com/datafeed/XAUUSD/{y}/{m:02d}/{d:02d}/BID_candles_min_1.bi5"
POINT = 1000.0


def fetch_day(day: date, client: httpx.Client) -> bytes | None:
    f = CACHE / f"{day.isoformat()}.bin"
    if f.exists():
        return f.read_bytes()
    url = URL.format(y=day.year, m=day.month - 1, d=day.day)   # month is 0-based
    for attempt in range(8):
        try:
            r = client.get(url, timeout=30)
            if r.status_code == 200 and r.content[:1] != b"<":
                raw = lzma.decompress(r.content) if r.content else b""
                f.write_bytes(raw)
                return raw
            if r.status_code == 404:
                f.write_bytes(b"")
                return b""
        except Exception:
            pass
        time.sleep(1.5 * (attempt + 1))
    return None


def download(start: date, end: date, workers: int = 4):
    CACHE.mkdir(parents=True, exist_ok=True)
    days = [start + timedelta(i) for i in range((end - start).days + 1)]
    days = [d for d in days if d.weekday() != 5]               # no Saturday files
    with httpx.Client(headers={"User-Agent": "Mozilla/5.0"}) as c, ThreadPoolExecutor(workers) as ex:
        res = list(ex.map(lambda d: fetch_day(d, c), days))
    missing = [d for d, r in zip(days, res) if r is None]
    return missing


def load_1m(start: date, end: date) -> pd.DataFrame:
    rows = []
    d = start
    while d <= end:
        f = CACHE / f"{d.isoformat()}.bin"
        if f.exists():
            raw = f.read_bytes()
            t0 = datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp()
            for i in range(len(raw) // 24):
                s, o, c, l, h, v = struct.unpack(">5if", raw[i * 24:(i + 1) * 24])
                if v > 0:
                    rows.append((t0 + s, o / POINT, h / POINT, l / POINT, c / POINT, v))
        d += timedelta(1)
    df = pd.DataFrame(rows, columns=["t", "open", "high", "low", "close", "volume"])
    df.index = pd.to_datetime(df.pop("t"), unit="s", utc=True)
    return df


def bars(start: date, end: date, rule: str = "15min") -> pd.DataFrame:
    m = load_1m(start, end)
    b = m.resample(rule, label="left", closed="left").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
    return b.dropna()


if __name__ == "__main__":
    a, b = (date.fromisoformat(x) for x in sys.argv[1:3])
    miss = download(a, b)
    print("missing days:", len(miss), [str(x) for x in miss[:10]])
