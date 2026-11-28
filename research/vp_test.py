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

BASE = dict(vpSetups=True, vpVol=1.5, vpRejOnly=True, vpTarget=True)   # v4.1
V42 = {**BASE, "beCrit": ("vol", "fri"), "beAt": 1.0}
VARIANTS = {"v4.2 (swing, reference)": V42}
SL_CAPS = {"normal SL": {}, "SL<=1ATR": {"maxSlAtr": 1.0}, "SL<=0.75ATR": {"maxSlAtr": 0.75},
           "SL<=0.5ATR": {"maxSlAtr": 0.5}, "SL<=50pips": {"maxSlUsd": 5.0}, "SL<=30pips": {"maxSlUsd": 3.0}}
for sl, slkw in SL_CAPS.items():
    for tg in (2.0, 3.0):
        for asia in (True, False):
            VARIANTS[f"{sl} | TP {tg:g}R | {'with' if asia else 'NO'} Asia"] = {
                **V42, **slkw, "targetR": tg, "maxBars": 8, "tsBars": 4, "beAt": 1.0,
                "vpTargetMin": 2.0, "vpTargetMax": tg, "skipSess": () if asia else ("Asia",)}
VARIANTS["v4.2 swing | NO Asia"] = {**V42, "skipSess": ("Asia",)}

def build():
    b = pd.read_pickle("data/seasonal_bars.pkl")
    m1 = load_1m(date(2023, 12, 1), date(2026, 11, 27))
    prof = session_profiles(m1)
    prof.to_pickle("data/profiles.pkl")
    b = attach_levels(b, prof)
    b["atr_rel"] = b.atr / b.atr.rolling(96 * 20).median()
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
    kw = dict(minVIntra=vv, rsiMinV=rv, targetR=tg, spread=0.30, allow=f"{o}|{h}|",
              useRsi=s in ("all", "rsi"), useVwap=s in ("all", "vwap"))
    kw.update(VARIANTS[vname])
    p = P(**kw)
    tr = run(b, p)
    if not tr.empty:
        tr = tr[(tr.entry >= a)]
    return q, vname, tr


if __name__ == "__main__":
    import os
    if not os.path.exists("data/vp_bars.pkl") or "atr_rel" not in pd.read_pickle("data/vp_bars.pkl").columns: build()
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
    T.to_csv("data/daytrade3_trades.csv", index=False)
