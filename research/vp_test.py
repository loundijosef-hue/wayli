"""Does the session volume profile improve v4?  Each quarter uses its v4 seasonal settings
(chosen on the same quarter of the previous year) + one volume-profile variant.
Variant is chosen on 2025, then judged blind on 2026.   python -m research.vp_test"""
import multiprocessing as mp
from datetime import date
import numpy as np
import pandas as pd
from research.backtest import run, P
from research.dukascopy import load_1m
from research.profile import session_profiles, attach_levels

VARIANTS = {
    "v4 (no profile)": {},
    "+VA rejection only (vol 1.5)": dict(vpSetups=True, vpVol=1.5, vpRejOnly=True),
    "+VA rejection only (vol 2.5)": dict(vpSetups=True, vpVol=2.5, vpRejOnly=True),
    "+VA rejection (1.5) + TP level": dict(vpSetups=True, vpVol=1.5, vpRejOnly=True, vpTarget=True),
    "level ≤0.5 ATR": dict(vpLevel=0.5),
    "level ≤0.25 ATR": dict(vpLevel=0.25),
    "+VA setups (vol 1.5)": dict(vpSetups=True, vpVol=1.5),
    "+VA setups (vol 2.5)": dict(vpSetups=True, vpVol=2.5),
    "VA setups only (vol 1.5)": dict(vpSetups=True, vpVol=1.5, vpOnlySetups=True),
    "VA setups only (vol 2.5)": dict(vpSetups=True, vpVol=2.5, vpOnlySetups=True),
    "TP at profile level": dict(vpTarget=True),
    "+VA setups + TP level": dict(vpSetups=True, vpVol=1.5, vpTarget=True),
    "level ≤0.5 + TP level": dict(vpLevel=0.5, vpTarget=True),
}


def build():
    b = pd.read_pickle("data/seasonal_bars.pkl")
    m1 = load_1m(date(2023, 12, 1), date(2026, 11, 27))
    prof = session_profiles(m1)
    prof.to_pickle("data/profiles.pkl")
    b = attach_levels(b, prof)
    b.to_pickle("data/vp_bars.pkl")
    print("sessions:", len(prof), "| median value-area width $", round((prof.vah - prof.val).median(), 1))


def picks():
    tab = pd.read_pickle("data/seasonal_table.pkl")
    out = {}
    for y in (2025, 2026):
        for k in (1, 2, 3, 4):
            q = f"{y - 1}Q{k}"
            out[f"{y}Q{k}"] = max((c for c, t in tab.items() if t[q]["n"] >= 8), key=lambda c: tab[c][q]["R"])
    return out


def one(job):
    q, combo, vname = job
    o, h, s, (vv, rv), tg = combo
    b = pd.read_pickle("data/vp_bars.pkl")
    y, k = int(q[:4]), int(q[-1])
    a = pd.Timestamp(year=y, month=3 * k - 2, day=1, tz="UTC")
    b = b[(b.index >= a - pd.Timedelta(days=3)) & (b.index < a + pd.DateOffset(months=3))]
    p = P(minVIntra=vv, rsiMinV=rv, targetR=tg, spread=0.30, allow=f"{o}|{h}|",
          useRsi=s in ("all", "rsi"), useVwap=s in ("all", "vwap"), **VARIANTS[vname])
    tr = run(b, p)
    if not tr.empty:
        tr = tr[(tr.entry >= a)]
    return q, vname, tr


if __name__ == "__main__":
    import os
    if not os.path.exists("data/vp_bars.pkl"): build()
    pk = picks()
    jobs = [(q, c, v) for q, c in pk.items() for v in VARIANTS]
    with mp.get_context("fork").Pool(8) as pool:
        res = pool.map(one, jobs)
    rows, alltr = [], []
    for q, v, tr in res:
        R = tr.R.sum() if len(tr) else 0.0
        w, l = (tr.R[tr.R > 0].sum(), -tr.R[tr.R < 0].sum()) if len(tr) else (0, 0)
        rows.append(dict(q=q, variant=v, n=len(tr), R=round(R, 1)))
        if len(tr):
            alltr.append(tr.assign(q=q, variant=v))
    d = pd.DataFrame(rows)
    pd.set_option("display.width", 250)
    tabR = d.pivot(index="variant", columns="q", values="R")
    tabN = d.pivot(index="variant", columns="q", values="n")
    tabR["2025 R"] = tabR[[c for c in tabR if c.startswith("2025Q")]].sum(axis=1)
    tabR["2026 R"] = tabR[[c for c in tabR if c.startswith("2026Q")]].sum(axis=1)
    tabR["2025 n"] = tabN[[c for c in tabN if c.startswith("2025")]].sum(axis=1)
    tabR["2026 n"] = tabN[[c for c in tabN if c.startswith("2026")]].sum(axis=1)
    print(tabR.round(1).sort_values("2025 R", ascending=False).to_string())
    T = pd.concat(alltr)
    T["year"] = T.q.str[:4]
    pf = lambda x: round(x[x > 0].sum() / -x[x < 0].sum(), 2) if (x < 0).any() else np.inf
    print(T.groupby(["variant", "year"]).R.agg(n="count", win=lambda x: round((x > 0).mean() * 100), pf=pf, R="sum").round(2).unstack().to_string())
    va = T[T.setup.str.startswith("VA") & T.variant.str.contains("vol 1.5")]
    print(va.groupby(["year", "setup"]).R.agg(n="count", avgR="mean", R="sum").round(2).to_string())
    T.to_csv("data/vp_trades.csv", index=False)
