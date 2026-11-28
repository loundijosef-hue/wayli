from datetime import date
import pandas as pd
from research.dukascopy import bars
from research.backtest import macro_daily, attach_macro, indicators, run, stats, P
m = macro_daily(); m.to_pickle("data/macro.pkl")
b = bars(date(2026, 5, 1), date(2026, 11, 27))
b = attach_macro(indicators(b), m)
b = b[b.index >= "2026-06-01"]
tr = run(b, P())
print("Dukascopy Jun1-Nov27 2026:", stats(tr))
print(tr.groupby("setup").R.agg(["count", "sum"]))
print("test (>=Oct24):", stats(tr[tr.entry >= "2026-10-24"]))
