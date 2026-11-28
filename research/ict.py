"""ICT 'Power of 3' (Accumulation → Manipulation → Distribution) day-trading backtest on gold.

  Accumulation : Asian range, 19:00–00:00 New York time (no trading).
  Manipulation : inside a kill zone (London 02:00–05:00 NY, New York 07:00–10:00 NY) price sweeps
                 the Asian high (→ look for shorts) or the Asian low (→ look for longs).
  Distribution : after the sweep, a market-structure shift (5m close through the last swing
                 pivot before the sweep extreme), optionally with a displacement candle, leaving
                 a fair-value gap (FVG). Entry on the FVG retrace (limit), SL beyond the sweep
                 extreme, TP = 2R or 3R, hard exit after 2h.
Execution is simulated on 1-minute candles (SL first if a minute touches both), $0.30 cost.
No Asian-session trades by construction.   python -m research.ict
"""
import itertools
import multiprocessing as mp
from dataclasses import dataclass, asdict
from datetime import date

import numpy as np
import pandas as pd

from research.dukascopy import load_1m

NY = "America/New_York"
KZ = {"London": (2, 5), "NewYork": (7, 10)}


@dataclass(frozen=True)
class IP:
    zones: tuple = ("London", "NewYork")
    entry: str = "ce"          # 'near' (first touch of FVG) | 'ce' (FVG midpoint) | 'market' (MSS close)
    targetR: float = 2.0
    disp: float = 0.0          # MSS candle body >= disp x ATR(5m)
    htf: str = "off"           # 'off' | 'd20' | 'd50' : trade only with prev-day close vs N-day SMA
    maxAsia: float = 9.0       # Asian range <= maxAsia x daily ATR(14) (consolidation filter)
    nyLevels: str = "asia"     # NY kill zone liquidity: 'asia' | 'asia+london' (also London H/L)
    beAt: float = 0.0          # >0: SL to entry once +beAt R
    validMin: int = 60         # limit order valid this many minutes
    maxHoldMin: int = 120
    minRisk: float = 1.0       # $ (10 pips) — smaller stops are skipped (cost would dominate)
    maxRiskAtr: float = 0.0    # >0: skip if SL wider than this x ATR(5m)
    cost: float = 0.30


def prepare(start=date(2023, 12, 1), end=date(2026, 11, 27)):
    m1 = load_1m(start, end)[["open", "high", "low", "close"]]
    ny = m1.index.tz_convert(NY)
    m1["day"] = (ny + pd.Timedelta(hours=5)).normalize().tz_localize(None)   # 19:00 NY starts next day
    m1["hny"] = ny.hour + ny.minute / 60
    m5 = m1[["open", "high", "low", "close"]].resample("5min").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    ny5 = m5.index.tz_convert(NY)
    m5["day"] = (ny5 + pd.Timedelta(hours=5)).normalize().tz_localize(None)
    m5["hny"] = ny5.hour + ny5.minute / 60
    tr = np.maximum(m5.high - m5.low, np.maximum(abs(m5.high - m5.close.shift()), abs(m5.low - m5.close.shift())))
    m5["atr"] = tr.ewm(alpha=1 / 14, adjust=False).mean()
    # daily (NY 17:00 close) for trend + daily ATR, known from the previous day
    d = m1.groupby("day").agg(high=("high", "max"), low=("low", "min"), close=("close", "last"))
    dtr = np.maximum(d.high - d.low, np.maximum(abs(d.high - d.close.shift()), abs(d.low - d.close.shift())))
    daily = pd.DataFrame({
        "atrD": dtr.rolling(14).mean().shift(1),
        "up20": (d.close > d.close.rolling(20).mean()).astype(float).where(d.close.rolling(20).mean().notna()).shift(1),
        "up50": (d.close > d.close.rolling(50).mean()).astype(float).where(d.close.rolling(50).mean().notna()).shift(1),
    })
    pd.to_pickle((m1, m5, daily), "data/ict_prep.pkl")
    return m1, m5, daily


def pivots_low(L, i_max):
    """indices j (2 <= j <= i_max-2) that are 5-bar swing lows."""
    return [j for j in range(2, i_max - 1) if L[j] == L[j - 2:j + 3].min()]


def scan_zone(b, hi, lo, p: IP):
    """b: 5m bars (dict of arrays) of one kill zone incl. 12 lead-in bars (index >= lead = in zone).
    Returns (dir, entry, sl, signal_ts) or None."""
    O, H, L, C, A, T, lead = b["o"], b["h"], b["l"], b["c"], b["a"], b["t"], b["lead"]
    n = len(C)
    extH, ixH, extL, ixL = -np.inf, -1, np.inf, -1
    for i in range(lead, n):
        if H[i] > hi and H[i] > extH: extH, ixH = H[i], i
        if L[i] < lo and L[i] < extL: extL, ixL = L[i], i
        for d in (-1, 1):
            ix = ixH if d == -1 else ixL
            if ix < 0 or i <= ix:
                continue
            # last swing pivot before the extreme (opposite side)
            if d == -1:
                piv = [j for j in range(max(2, ix - 30), ix) if j + 2 <= i and L[j] == L[j - 2:j + 3].min()]
                if not piv or C[i] >= L[piv[-1]]: continue
                if C[i - 1] < L[piv[-1]]: continue                       # first close through only
            else:
                piv = [j for j in range(max(2, ix - 30), ix) if j + 2 <= i and H[j] == H[j - 2:j + 3].max()]
                if not piv or C[i] <= H[piv[-1]]: continue
                if C[i - 1] > H[piv[-1]]: continue
            if p.disp > 0 and abs(C[i] - O[i]) < p.disp * A[i]:
                continue
            # most recent FVG in the leg extreme -> now
            fvg = None
            for j in range(i, ix + 1, -1):
                if d == -1 and H[j] < L[j - 2]: fvg = (H[j], L[j - 2]); break
                if d == 1 and L[j] > H[j - 2]: fvg = (H[j - 2], L[j]); break
            if p.entry != "market" and fvg is None:
                continue
            ext = extH if d == -1 else extL
            if p.entry == "market": e = C[i]
            elif p.entry == "ce": e = (fvg[0] + fvg[1]) / 2
            else: e = fvg[0] if d == -1 else fvg[1]
            sl = ext + (-d) * (0.1 * A[i] + 0.15)
            risk = (sl - e) * (-d)
            if risk < p.minRisk or (p.maxRiskAtr and risk > p.maxRiskAtr * A[i]):
                return None
            return d, e, sl, T[i]
    return None


def execute(m1t, mO, mH, mL, mC, sig, p: IP, zone_end):
    d, e, sl, ts = sig
    risk = abs(e - sl)
    tp = e + d * risk * p.targetR
    k = np.searchsorted(m1t, ts + np.timedelta64(5, "m"))       # first minute after the signal bar closed
    if p.entry == "market":
        e = mO[k] if k < len(mO) else e
        risk = abs(e - sl); tp = e + d * risk * p.targetR
        if risk <= 0: return None
        f = k
    else:
        until = ts + np.timedelta64(p.validMin, "m")
        f = None
        while k < len(m1t) and m1t[k] < until:
            if d == -1:
                if mH[k] >= sl or mL[k] <= tp: return None              # invalidated / ran away
                if mH[k] >= e: f = k; break
            else:
                if mL[k] <= sl or mH[k] >= tp: return None
                if mL[k] <= e: f = k; break
            k += 1
        if f is None: return None
    stop, be = sl, False
    end = m1t[f] + np.timedelta64(p.maxHoldMin, "m")
    j = f
    while j < len(m1t):
        hi, lo = mH[j], mL[j]
        if (d == 1 and lo <= stop) or (d == -1 and hi >= stop):
            x, why = stop, ("be" if be else "sl"); break
        if (d == 1 and hi >= tp) or (d == -1 and lo <= tp):
            x, why = tp, "tp"; break
        if p.beAt and not be and (mC[j] - e) * d >= p.beAt * risk:
            stop, be = e, True
        if j + 1 >= len(m1t) or m1t[j + 1] >= end:
            x, why = mC[j], "time"; break
        j += 1
    R = (d * (x - e) - p.cost) / risk
    return dict(entry=pd.Timestamp(m1t[f], tz="UTC"), exit=pd.Timestamp(m1t[j], tz="UTC"), dir=d, e=e, sl=sl, tp=tp,
                risk=risk, R=R, why=why)


_DATA = {}


def _load():
    if not _DATA:
        m1, m5, daily = pd.read_pickle("data/ict_prep.pkl")
        _DATA["m1"] = (m1.index.values.astype("datetime64[ns]"), m1.open.values, m1.high.values, m1.low.values, m1.close.values)
        days = {}
        g5 = {k: v for k, v in m5.groupby("day")}
        for day, x in m1.groupby("day"):
            if day not in g5 or day not in daily.index: continue
            asia = x[x.hny >= 19]
            if len(asia) < 120: continue
            lon = x[(x.hny >= 0) & (x.hny < 5)]
            y = g5[day]
            zs = {}
            for z, (a, bnd) in KZ.items():
                inz = (y.hny >= a) & (y.hny < bnd)
                if inz.sum() < 20: continue
                first = np.flatnonzero(inz.values)[0]
                s = y.iloc[max(0, first - 12): np.flatnonzero(inz.values)[-1] + 1]
                zs[z] = dict(o=s.open.values, h=s.high.values, l=s.low.values, c=s.close.values, a=s.atr.values,
                             t=s.index.values.astype("datetime64[ns]"), lead=first - max(0, first - 12))
            days[day] = dict(ah=asia.high.max(), al=asia.low.min(), lh=lon.high.max() if len(lon) else np.nan,
                             ll=lon.low.min() if len(lon) else np.nan, zs=zs, **daily.loc[day].to_dict())
        _DATA["days"] = days
    return _DATA


def run(p: IP) -> pd.DataFrame:
    D = _load()
    m1t, mO, mH, mL, mC = D["m1"]
    out, busy_until = [], np.datetime64("1970-01-01")
    for day, dd in D["days"].items():
        if not np.isnan(dd["atrD"]) and (dd["ah"] - dd["al"]) > p.maxAsia * dd["atrD"]:
            continue
        up = dd.get("up20" if p.htf == "d20" else "up50") if p.htf != "off" else np.nan
        for z in p.zones:
            if z not in dd["zs"]: continue
            b = dd["zs"][z]
            if b["t"][-1] < busy_until: continue
            hi, lo = dd["ah"], dd["al"]
            if z == "NewYork" and p.nyLevels == "asia+london" and not np.isnan(dd["lh"]):
                hi, lo = max(hi, dd["lh"]), min(lo, dd["ll"])
            sig = scan_zone(b, hi, lo, p)
            if sig is None: continue
            if p.htf != "off" and not np.isnan(up) and (up == 1) != (sig[0] == 1): continue
            tr = execute(m1t, mO, mH, mL, mC, sig, p, None)
            if tr is None: continue
            if tr["entry"].to_datetime64() < busy_until: continue
            busy_until = tr["exit"].to_datetime64()
            out.append(dict(day=day, zone=z, **tr))
    return pd.DataFrame(out)


def summary(tr):
    if tr.empty: return dict(n=0, win=np.nan, pf=np.nan, R=0.0, dd=0.0, stk=0)
    r = tr.R.values
    c = np.cumsum(r); dd = (np.maximum.accumulate(np.r_[0, c])[1:] - c).max()
    stk = k = 0
    for x in r:
        k = k + 1 if x < 0 else 0; stk = max(stk, k)
    w, l = r[r > 0].sum(), -r[r < 0].sum()
    return dict(n=len(r), win=round((r > 0).mean() * 100), pf=round(w / l, 2) if l else np.inf,
                R=round(r.sum(), 1), dd=round(dd, 1), stk=stk)


GRID = dict(
    zones=[("London", "NewYork"), ("London",), ("NewYork",)],
    entry=["near", "ce", "market"],
    targetR=[2.0, 3.0],
    disp=[0.0, 1.0],
    htf=["off", "d20", "d50"],
    maxAsia=[9.0, 0.5],
    nyLevels=["asia", "asia+london"],
    beAt=[0.0, 1.0],
)
TEXTBOOK = IP()   # both kill zones, FVG midpoint entry, 2R, no filters — fixed before looking at results


def one(kw):
    p = IP(**kw)
    tr = run(p)
    res = {}
    for y in (2024, 2025, 2026):
        res[y] = summary(tr[tr.entry.dt.year == y] if len(tr) else tr)
    return kw, res


if __name__ == "__main__":
    import os, sys
    if not os.path.exists("data/ict_prep.pkl") or "prep" in sys.argv:
        prepare()
    _load()
    keys = list(GRID)
    combos = [dict(zip(keys, v)) for v in itertools.product(*GRID.values())]
    combos = [c for c in combos if not (c["nyLevels"] != "asia" and "NewYork" not in c["zones"])]
    with mp.get_context("fork").Pool(8) as pool:
        res = pool.map(one, combos)
    rows = []
    for kw, r in res:
        rows.append({**{k: (" + ".join(v) if isinstance(v, tuple) else v) for k, v in kw.items()},
                     **{f"{k}{y % 100}": r[y][k] for y in r for k in ("n", "win", "pf", "R", "dd", "stk")}})
    d = pd.DataFrame(rows)
    d.to_csv("data/ict_grid.csv", index=False)
    pd.set_option("display.width", 300); pd.set_option("display.max_columns", 40)
    d["R2425"] = d.R24 + d.R25
    print("combos:", len(d), "| positive all 3 years:", ((d.R24 > 0) & (d.R25 > 0) & (d.R26 > 0)).sum(),
          "| positive 2024+2025:", ((d.R24 > 0) & (d.R25 > 0)).sum())
    sel = d[(d.n24 >= 40) & (d.n25 >= 40)].sort_values("R2425", ascending=False)
    print("TOP 15 chosen on 2024+2025 (2026 = blind):")
    print(sel.head(15).to_string(index=False))
    print("Blind 2026 of the top 10 / top 50 (avg R):", round(sel.head(10).R26.mean(), 1), round(sel.head(50).R26.mean(), 1),
          "| all combos avg 2026 R:", round(d.R26.mean(), 1))
    tb = one(asdict(TEXTBOOK))[1]
    print("TEXTBOOK:", tb)
