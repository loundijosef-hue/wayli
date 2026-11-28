"""Write the seasonal settings table: quarter Q of `year` uses the best setting of quarter Q of year-1.
Run after research.seasonal:  python -m research.calibrate 2027"""
import sys
import pandas as pd
import yaml
from research.seasonal import name

year = int(sys.argv[1])
tab = pd.read_pickle("data/seasonal_table.pkl")
out = {}
for k in (1, 2, 3, 4):
    q = f"{year - 1}Q{k}"
    best = max((c for c, t in tab.items() if t[q]["n"] >= 8), key=lambda c: tab[c][q]["R"], default=None)
    if best is None:
        continue
    o, h, s, (vv, rv), tg = best
    out[f"Q{k}"] = dict(obos=o, htf=h, setups=s, vwap_volume=vv, rsi_volume=rv, target_r=tg,
                        calibrated_on=q, calib_trades=tab[best][q]["n"], calib_R=float(tab[best][q]["R"]),
                        label=name(best))
path = f"config/quarter_params_{year}.yaml"
yaml.safe_dump(out, open(path, "w"), sort_keys=False, allow_unicode=True)
print(open(path).read())
