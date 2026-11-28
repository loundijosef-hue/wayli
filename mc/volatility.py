"""GVZ rule of 16: implied 1-day move ≈ GVZ / 16 (√252 ≈ 15.87)."""
from dataclasses import dataclass
from functools import lru_cache
import time


@dataclass
class ExpectedMove:
    gvz: float
    gold_price: float
    pct: float        # expected 1-day move, %
    usd: float        # expected 1-day move, $


def expected_move(gvz: float, gold_price: float) -> ExpectedMove:
    pct = gvz / 16
    return ExpectedMove(gvz, gold_price, pct, gold_price * pct / 100)


def _last_close(ticker: str) -> float:
    import yfinance as yf
    hist = yf.Ticker(ticker).history(period="5d")
    if hist.empty:
        raise RuntimeError(f"no data for {ticker}")
    return float(hist["Close"].iloc[-1])


@lru_cache(maxsize=1)
def _cached(bucket: int) -> ExpectedMove:
    return expected_move(_last_close("^GVZ"), _last_close("GC=F"))


def live_expected_move() -> ExpectedMove:
    """GVZ + COMEX gold futures from Yahoo, cached 15 minutes."""
    return _cached(int(time.time() // 900))
