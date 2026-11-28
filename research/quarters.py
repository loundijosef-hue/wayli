"""Quarter-by-quarter test on Dukascopy XAUUSD 15m (2024-Q1 → 2026-Q4).
Fixed rules (exactly the live v3 settings) vs adaptive volume thresholds."""
from datetime import date
import numpy as np
import pandas as pd
from research.dukascopy import bars
from research.backtest import attach_macro, indicators, run, stats, P

m = pd.read_pickle("data/macro.pkl")
raw = bars(date(2023, 12, 1), date(2026, 11, 27))
print("bars:", len(raw), raw.index[0], raw.index[-1])

# Calibrate the adaptive percentiles ONLY on the original tuning window (Jun–Nov 2026):
# which percentile of vIntra do 2.5x and 1.2x correspond to there?
b0 = indicators(raw)
cal = b0[(b0.index >= "2026-06-01")].vIntra.dropna()
p_rev = (cal < 2.5).mean()
p_rsi = (cal < 1.2).mean()
print(f"calibration: 2.5x = {p_rev:.3f} pct, 1.2x = {p_rsi:.3f} pct of session bars")

b = attach_macro(indicators(raw, adapt_days=60, adapt_pct=(p_rev, p_rsi)), m)
b = b[b.index >= "2024-01-01"]
b["q"] = b.index.tz_convert(None).to_period("Q").astype(str)

runs = {
    "fixed": P(),
    "fixed+spread": P(spread=0.30),
    "adaptive": P(adaptive=True),
    "adaptive+spread": P(adaptive=True, spread=0.30),
}
res = {k: run(b, p) for k, p in runs.items()}
rows = []
for k, tr in res.items():
    tr["q"] = pd.DatetimeIndex(tr.entry).tz_convert(None).to_period("Q").astype(str)
    for q in sorted(b.q.unique()):
        s = stats(tr[tr.q == q]); s.update(run=k, q=q); rows.append(s)
    s = stats(tr); s.update(run=k, q="ALL"); rows.append(s)
out = pd.DataFrame(rows)
pd.set_option("display.width", 200)
print(out.pivot(index="q", columns="run", values=["trades", "pf", "R"]).to_string())
print(out[out.q == "ALL"].to_string())

# session volume profile per quarter: median bar volume + threshold quantiles
prof = b.groupby(["q", "sess"]).agg(med_vol=("volume", "median"),
                                    p_hit25=("vIntra", lambda x: (x >= 2.5).mean() * 100),
                                    thr_rev=("thrRev", "median"), thr_rsi=("thrRsi", "median")).round(3)
print(prof.unstack("sess").to_string())
out.to_csv("data/quarters.csv", index=False)
for k, tr in res.items():
    tr.to_csv(f"data/trades_{k}.csv", index=False)
