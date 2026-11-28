"""Seasonal calibration: settings for quarter Q of year Y are chosen on quarter Q of year Y-1.

Menu of settings (all keep the macro bias + GVZ pause + $0.30 round-trip cost):
  obos  : off | guard (no longs if 1h RSI>70, no shorts if 1h RSI<30)
          | extreme (longs only if 15m RSI was <30 in the last 8 bars, shorts if >70)
          | pullback (longs only if 1h RSI<50, shorts only if 1h RSI>50)
  htf   : off | d50 / d100 (prev daily close vs 50/100-day SMA) | 4h (4h close vs 4h EMA50) | 4h+d100
  setups: all | vwap | rsi
  volume: (VWAP spike x, RSI retest x) = (2.0,1.0) (2.5,1.2) (3.0,1.5)
  target: 2R | 3R
Run:  python -m research.seasonal
"""
import itertools
import multiprocessing as mp
from datetime import date

import numpy as np
import pandas as pd

from research.backtest import attach_macro, indicators, run, P
from research.dukascopy import bars

OBOS = ["off", "guard", "extreme", "pullback"]
HTF = ["off", "d50", "d100", "4h", "4h+d100"]
SETUPS = ["all", "vwap", "rsi"]
VOLS = [(2.0, 1.0), (2.5, 1.2), (3.0, 1.5)]
TARGETS = [2.0, 3.0]
V3 = ("off", "off", "all", (2.5, 1.2), 3.0)          # the live v3 rules
A_PRIORI = ("guard", "d100", "all", (2.5, 1.2), 3.0)  # chosen before looking at any result


def rsi(c: pd.Series, n=14) -> pd.Series:
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d).clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


def htf_value(raw: pd.DataFrame, rule: str, f, b_index) -> np.ndarray:
    """Value of a completed higher-timeframe bar, as known at each 15m bar's close (no look-ahead)."""
    h = raw.resample(rule, label="left", closed="left").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    v = f(h)
    v.index = v.index + pd.Timedelta(rule)                       # known when the HTF bar closes
    closes = b_index + pd.Timedelta("15min")
    return v.reindex(v.index.union(closes)).ffill().reindex(closes).values


def build():
    raw = bars(date(2023, 9, 1), date(2026, 11, 27))
    m = pd.read_pickle("data/macro.pkl")
    b = attach_macro(indicators(raw), m)
    b["rsi1h"] = htf_value(raw, "1h", lambda h: rsi(h.close), b.index)
    b["up4h"] = htf_value(raw, "4h", lambda h: (h.close > h.close.ewm(span=50, adjust=False).mean()).astype(float), b.index)
    wasOS = (b.rsi.rolling(8).min() < 30).values
    wasOB = (b.rsi.rolling(8).max() > 70).values
    r1 = b.rsi1h.values
    ob = {
        "off": (np.ones(len(b), bool), np.ones(len(b), bool)),
        "guard": (~(r1 > 70), ~(r1 < 30)),
        "extreme": (wasOS, wasOB),
        "pullback": (r1 < 50, r1 > 50),
    }
    d50, d100, u4 = b.trendUp50.values, b.trendUp100.values, b.up4h.values
    T = lambda x: np.isnan(x) | (x == 1)
    F = lambda x: np.isnan(x) | (x == 0)
    hf = {
        "off": (np.ones(len(b), bool), np.ones(len(b), bool)),
        "d50": (T(d50), F(d50)), "d100": (T(d100), F(d100)), "4h": (T(u4), F(u4)),
        "4h+d100": (T(u4) & T(d100), F(u4) & F(d100)),
    }
    for o, h in itertools.product(OBOS, HTF):
        b[f"{o}|{h}|L"] = ob[o][0] & hf[h][0]
        b[f"{o}|{h}|S"] = ob[o][1] & hf[h][1]
    b = b[b.index >= "2024-01-01"].copy()
    b.to_pickle("data/seasonal_bars.pkl")
    return b


def one(combo):
    o, h, s, (vv, rv), tg = combo
    b = pd.read_pickle("data/seasonal_bars.pkl")
    p = P(minVIntra=vv, rsiMinV=rv, targetR=tg, spread=0.30, allow=f"{o}|{h}|",
          useRsi=s in ("all", "rsi"), useVwap=s in ("all", "vwap"))
    tr = run(b, p)
    if tr.empty:
        return combo, pd.DataFrame(columns=["q", "R", "win"])
    tr["q"] = pd.DatetimeIndex(tr.entry).tz_convert(None).to_period("Q").astype(str)
    return combo, tr[["q", "R"]].assign(win=tr.R > 0)


def name(c):
    o, h, s, (vv, rv), tg = c
    return f"OB/OS {o} · HTF {h} · {s} · vol {vv}/{rv} · {tg:g}R"


def agg(tr, q):
    x = tr[tr.q == q]
    if x.empty:
        return dict(n=0, R=0.0, pf=np.nan, win=np.nan)
    w, l = x.R[x.R > 0].sum(), -x.R[x.R < 0].sum()
    return dict(n=len(x), R=round(x.R.sum(), 1), pf=round(w / l, 2) if l else np.inf, win=round(x.win.mean() * 100))


if __name__ == "__main__":
    b = build()
    print("bars", len(b))
    combos = list(itertools.product(OBOS, HTF, SETUPS, VOLS, TARGETS))
    with mp.get_context("fork").Pool(8) as pool:
        res = dict(pool.map(one, combos))
    quarters = [f"{y}Q{k}" for y in (2024, 2025, 2026) for k in (1, 2, 3, 4)]
    tab = {c: {q: agg(tr, q) for q in quarters} for c, tr in res.items()}
    pd.to_pickle(tab, "data/seasonal_table.pkl")

    def pick(qs, min_n=8):
        best, bestR = None, -1e9
        for c, t in tab.items():
            n = sum(t[q]["n"] for q in qs)
            R = sum(t[q]["R"] for q in qs)
            if n >= min_n and R > bestR:
                best, bestR = c, R
        return best, bestR

    rows = []
    for y in (2025, 2026):
        for k in (1, 2, 3, 4):
            q, prev_q = f"{y}Q{k}", f"{y-1}Q{k}"
            idx = quarters.index(q)
            seas, seasR = pick([prev_q])
            trail, _ = pick(quarters[idx - 4:idx], min_n=30)
            rows.append(dict(
                quarter=q,
                v3=tab[V3][q]["R"], v3_n=tab[V3][q]["n"],
                apriori=tab[A_PRIORI][q]["R"],
                seasonal=tab[seas][q]["R"], seasonal_n=tab[seas][q]["n"], seasonal_inR=seasR,
                trailing=tab[trail][q]["R"],
                seasonal_pick=name(seas), trailing_pick=name(trail)))
    out = pd.DataFrame(rows)
    pd.set_option("display.width", 250); pd.set_option("display.max_colwidth", 70)
    print(out.drop(columns=["seasonal_pick", "trailing_pick"]).to_string(index=False))
    print(out[["quarter", "seasonal_pick"]].to_string(index=False))
    for y in ("2025", "2026"):
        s = out[out.quarter.str.startswith(y)]
        print(y, "TOTAL R  v3", round(s.v3.sum(), 1), "| a-priori", round(s.apriori.sum(), 1),
              "| seasonal", round(s.seasonal.sum(), 1), "| trailing-12m", round(s.trailing.sum(), 1))
    # how many of the 360 combos are positive in BOTH years, per quarter (is anything stable?)
    for k in (1, 2, 3, 4):
        both = [c for c, t in tab.items() if t[f"2025Q{k}"]["R"] > 0 and t[f"2026Q{k}"]["R"] > 0
                and t[f"2025Q{k}"]["n"] >= 8 and t[f"2026Q{k}"]["n"] >= 8]
        print(f"Q{k}: {len(both)}/{len(tab)} settings positive in both 2025 and 2026")
    # overall robustness: settings positive in most quarters 2024Q1-2026Q4
    score = sorted(((sum(t[q]["R"] > 0 for q in quarters), sum(t[q]["R"] for q in quarters), c) for c, t in tab.items()), reverse=True)[:8]
    for pos, R, c in score:
        print(f"{pos}/12 positive quarters, total {R:+.1f}R  {name(c)}")
    out.to_csv("data/seasonal_results.csv", index=False)
