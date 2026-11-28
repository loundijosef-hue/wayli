"""Session volume profiles (like TradingView's SVP HD) built from 1-minute candles.

Per session (Asia 21-07 UTC, London 07-12, New York 12-21): volume at price ($1 bins, each 1m
bar's volume placed at its hlc3), POC, 70% value area (VAH/VAL). Then, for every 15m bar, the
levels known BEFORE that bar: previous session POC/VAH/VAL + up to 5 most recent naked POCs
(POCs no later bar has traded through yet).
"""
import numpy as np
import pandas as pd

BIN = 1.0
NAKED_MAX = 5


def sess_of(idx: pd.DatetimeIndex) -> np.ndarray:
    h = idx.hour
    return np.where((h < 7) | (h >= 21), "Asia", np.where(h < 12, "London", "NewYork"))


def session_profiles(m1: pd.DataFrame) -> pd.DataFrame:
    """One row per session: start, end, poc, vah, val."""
    s = sess_of(m1.index)
    blk = np.r_[0, np.cumsum(s[1:] != s[:-1])]
    px = ((m1.high + m1.low + m1.close) / 3).values
    vol = m1.volume.values
    rows = []
    starts = np.r_[0, np.flatnonzero(np.diff(blk)) + 1, len(blk)]
    for a, z in zip(starts[:-1], starts[1:]):
        if z - a < 30:
            continue
        p, v = px[a:z], vol[a:z]
        lo = np.floor(p.min() / BIN) * BIN
        idx = ((p - lo) / BIN).astype(int)
        hist = np.bincount(idx, weights=v)
        poc_i = int(hist.argmax())
        total, acc = hist.sum(), hist[poc_i]
        i0 = i1 = poc_i
        while acc < 0.7 * total and (i0 > 0 or i1 < len(hist) - 1):
            up = hist[i1 + 1] if i1 < len(hist) - 1 else -1
            dn = hist[i0 - 1] if i0 > 0 else -1
            if up >= dn:
                i1 += 1; acc += up
            else:
                i0 -= 1; acc += dn
        rows.append(dict(start=m1.index[a], end=m1.index[z - 1] + pd.Timedelta("1min"), sess=s[a],
                         poc=lo + (poc_i + 0.5) * BIN, vah=lo + (i1 + 1) * BIN, val=lo + i0 * BIN))
    return pd.DataFrame(rows)


def attach_levels(b: pd.DataFrame, prof: pd.DataFrame) -> pd.DataFrame:
    """Add pPOC/pVAH/pVAL (last completed session) and nk0..nk4 (naked POCs) to 15m bars."""
    b = b.copy()
    ends = prof.end.values
    n = len(b)
    pPOC, pVAH, pVAL = (np.full(n, np.nan) for _ in range(3))
    naked = np.full((n, NAKED_MAX), np.nan)
    live = []                      # naked POCs (price), newest last
    j = 0                          # next profile to become "known"
    H, L = b.high.values, b.low.values
    t = b.index.values
    for i in range(n):
        while j < len(prof) and ends[j] <= t[i]:
            live.append(prof.poc.values[j]); j += 1
        if j > 0:
            pPOC[i], pVAH[i], pVAL[i] = prof.poc.values[j - 1], prof.vah.values[j - 1], prof.val.values[j - 1]
        # snapshot (excluding the session that just finished: it's pPOC already)
        nk = live[:-1][-NAKED_MAX:]
        naked[i, :len(nk)] = nk[::-1]
        # this bar trades through some naked POCs -> they are no longer naked
        live = [x for x in live if not (L[i] <= x <= H[i])] if live else live
        live = live[-50:]
    b["pPOC"], b["pVAH"], b["pVAL"] = pPOC, pVAH, pVAL
    for k in range(NAKED_MAX):
        b[f"nk{k}"] = naked[:, k]
    return b
