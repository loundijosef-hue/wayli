"""Walk-forward: pick variants on TRAIN (2024Q1–2025Q2), judge them on TEST (2025Q3–2026Q2),
then show the tuned window (2026 Jun–Nov) separately. Dukascopy 15m, $0.30 round-trip cost."""
from datetime import date
import pandas as pd
from research.dukascopy import bars
from research.backtest import attach_macro, indicators, run, stats, P

m = pd.read_pickle("data/macro.pkl")
b = attach_macro(indicators(bars(date(2023, 9, 1), date(2026, 11, 27))), m)
b = b[b.index >= "2024-01-01"]
W = {"train 24Q1-25Q2": ("2024-01-01", "2025-07-01"), "test 25Q3-26May": ("2025-07-01", "2026-06-01"),
     "tuned Jun-Nov26": ("2026-06-01", "2027-01-01")}
V = {
    "live v3": P(),
    "VWAP only": P(useRsi=False),
    "RSI only": P(useVwap=False),
    "trend50 all": P(trend=50),
    "trend50 RSI-only": P(trend=50, rsiOnlyTrend=True),
    "trend20 all": P(trend=20),
    "trend100 all": P(trend=100),
    "VWAP only + trend50": P(useRsi=False, trend=50),
    "RSI vol 1.5": P(rsiMinV=1.5),
    "no macro": P(useMacro=False),
    "macro strict (align>=0)": P(minAlign=0.0),
}
rows = []
for name, p in V.items():
    p.spread = 0.30
    tr = run(b, p)
    for w, (a, z) in W.items():
        s = stats(tr[(tr.entry >= a) & (tr.entry < z)]) if len(tr) else stats(tr)
        rows.append(dict(variant=name, window=w, n=s["trades"], win=s["win"], pf=s["pf"], R=s["R"], dd=s["dd"]))
o = pd.DataFrame(rows)
pd.set_option("display.width", 220)
print(o.pivot(index="variant", columns="window", values=["n", "pf", "R"]).to_string())
