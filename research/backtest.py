"""Python port of tradingview/monte_christo_backtest.pine (v3) for long-history tests.

Same rules as the Pine strategy: VWAP reversal/continuation on volume spikes, RSI cross→retest,
macro bias (real yields + DXY), GVZ top-10% pause, 3R target, time stop, no break-even.

Extra (opt-in): adaptive volume thresholds = percentile of the same session's bar volumes over the
trailing N days, so the bar for a "spike" re-calibrates every quarter / broker.
"""
from dataclasses import dataclass, field
from io import StringIO

import httpx
import numpy as np
import pandas as pd


# ── macro (daily) ────────────────────────────────────────────────────────
def macro_daily(start="2022-01-01") -> pd.DataFrame:
    import yfinance as yf
    fred = httpx.get("https://fred.stlouisfed.org/graph/fredgraph.csv?id=DFII10", timeout=60,
                     headers={"User-Agent": "Mozilla/5.0"}).text
    ry = pd.read_csv(StringIO(fred))
    ry.columns = ["date", "ry"]
    ry["date"] = pd.to_datetime(ry["date"])
    ry["ry"] = pd.to_numeric(ry["ry"], errors="coerce")
    ry = ry.dropna().set_index("date")["ry"]
    dxy = yf.download("DX-Y.NYB", start=start, progress=False, auto_adjust=False)["Close"].squeeze()
    gvz = yf.download("^GVZ", start=start, progress=False, auto_adjust=False)["Close"].squeeze()
    for s in (dxy, gvz):
        s.index = pd.to_datetime(s.index).tz_localize(None)
    out = pd.DataFrame({
        "ryChg": (ry - ry.shift(5)) * 100,                      # bp over 5 days
        "dxyChg": (dxy / dxy.shift(5) - 1) * 100,               # % over 5 days
    })
    # Pine ta.percentrank: % of the previous `len` values <= current
    g = gvz.dropna()
    pr = g.rolling(253).apply(lambda w: (w[:-1] <= w[-1]).mean() * 100, raw=True)
    out = out.join(pr.rename("gvzPct"), how="outer")
    return out.sort_index()


def attach_macro(b: pd.DataFrame, m: pd.DataFrame) -> pd.DataFrame:
    """Each bar sees the previous completed daily value (Pine: request.security(...)[1])."""
    b = b.copy()
    day = b.index.tz_convert(None).normalize()
    for col in ("ryChg", "dxyChg", "gvzPct"):
        s = m[col].dropna()
        idx = np.searchsorted(s.index.values, day.values, side="left") - 1   # strictly before today
        vals = np.where(idx >= 0, s.values[np.clip(idx, 0, None)], np.nan)
        b[col] = vals
    clip = lambda x: np.clip(x, -1, 1)
    ry = np.nan_to_num(b["ryChg"].values)
    dx = np.nan_to_num(b["dxyChg"].values)
    b["bias"] = (3 * clip(-ry / 10) + 2 * clip(-dx)) / 5
    return b


# ── indicators ───────────────────────────────────────────────────────────
def rma(x: pd.Series, n: int) -> pd.Series:
    return x.ewm(alpha=1 / n, adjust=False).mean()


def indicators(b: pd.DataFrame, band=2.0, rsi_len=14, rsi_ma=14, adapt_days=60, adapt_pct=None) -> pd.DataFrame:
    b = b.copy()
    # trading day anchored at 17:00 New York (FX/CFD daily session, like TradingView "D")
    ny = b.index.tz_convert("America/New_York")
    b["tday"] = (ny + pd.Timedelta(hours=7)).date
    src = (b.high + b.low + b.close) / 3
    g = b.groupby("tday", sort=False)
    v = b.volume
    sv, svv, sv2 = (v).groupby(b.tday).cumsum(), (src * v).groupby(b.tday).cumsum(), (src * src * v).groupby(b.tday).cumsum()
    vw = svv / sv
    sd = np.sqrt(np.maximum(sv2 / sv - vw * vw, 0))
    b["vw"], b["upB"], b["loB"] = vw, vw + band * sd, vw - band * sd
    b["rvol"] = v / v.rolling(20).mean()
    tr = pd.concat([b.high - b.low, (b.high - b.close.shift()).abs(), (b.low - b.close.shift()).abs()], axis=1).max(axis=1)
    b["atr"] = rma(tr, 14)
    ch = b.close.diff()
    rs = rma(ch.clip(lower=0), rsi_len) / rma((-ch).clip(lower=0), rsi_len)
    b["rsi"] = 100 - 100 / (1 + rs)
    b["rsiMa"] = b.rsi.rolling(rsi_ma).mean()
    h = b.index.hour
    b["sess"] = np.where((h < 7) | (h >= 21), "Asia", np.where(h < 12, "London", "NewYork"))
    # session block id (a new block every time the session label changes)
    blk = (b.sess != b.sess.shift()).cumsum()
    b["blk"] = blk
    prev_sum = v.groupby(blk).cumsum() - v
    prev_n = v.groupby(blk).cumcount()
    b["vIntra"] = np.where(prev_n > 0, v / (prev_sum / prev_n.replace(0, np.nan)), np.nan)
    # adaptive: percentile rank of this bar's vIntra vs the same session over the trailing N days
    if adapt_pct is not None:
        b["vRank"] = np.nan
        for s in ("Asia", "London", "NewYork"):
            m = b.sess == s
            x = b.loc[m, "vIntra"]
            bars_per_day = {"Asia": 40, "London": 20, "NewYork": 36}[s]
            win = adapt_days * bars_per_day
            # rank vs the PAST window only (no look-ahead)
            q = x.shift(1).rolling(win, min_periods=win // 3)
            b.loc[m, "thrRev"] = q.quantile(adapt_pct[0]).values
            b.loc[m, "thrRsi"] = q.quantile(adapt_pct[1]).values
    # daily trend: previous trading day's close vs its N-day SMA
    dc = b.groupby("tday").close.last()
    for N in (20, 50, 100):
        up = (dc > dc.rolling(N).mean()).astype(float).where(dc.rolling(N).mean().notna())
        b[f"trendUp{N}"] = b.tday.map(up.shift(1))
    return b


# ── simulation ───────────────────────────────────────────────────────────
@dataclass
class P:
    minVIntra: float = 2.5
    rvolSpike: float = 2.0
    rsiMinV: float = 1.2
    retestMax: int = 20
    slBufAtr: float = 0.25
    targetR: float = 3.0
    riskPct: float = 0.5
    tsBars: int = 24
    minAlign: float = -0.15
    useMacro: bool = True
    useGvz: bool = True
    adaptive: bool = False      # use thrRev / thrRsi columns instead of fixed multiples
    spread: float = 0.0         # $ cost per round trip (spread + slippage), in price units
    capital: float = 25000.0
    useRsi: bool = True
    useVwap: bool = True
    trend: int = 0              # 0 off; N = only trade in direction of prev-day close vs N-day SMA
    rsiOnlyTrend: bool = False  # trend filter only for RSI retests
    allow: str = ''             # column prefix with per-bar allowL/allowS masks (OB/OS + higher-TF filters)
    # session volume profile (research/profile.py columns pPOC/pVAH/pVAL/nk0..4)
    vpLevel: float = 0.0        # >0: only take trades whose reference price is within this many ATR of a profile level
    vpSetups: bool = False      # add value-area rejection / acceptance setups
    vpVol: float = 1.5          # volume (x session) needed for the value-area setups
    vpTarget: bool = False      # TP at the next profile level if it is 2-5R away (else targetR)
    vpOnlySetups: bool = False  # trade ONLY the value-area setups
    vpRejOnly: bool = False     # value-area setups: rejections only (no acceptance/breakout)
    maxAtrRel: float = 0.0      # >0: skip entries when ATR > this x its 20-day median (volatility expansion)
    force4h: bool = False       # always require the 4h trend (on top of the seasonal filter)
    noFriday: bool = False      # no new entries on Friday (trading day, NY close)
    skipNY: str = ''            # '' | 'va' (no value-area setups in New York) | 'all'
    beCrit: tuple = ()          # risky-trade criteria -> break-even: 'vol' (ATR>1.2x), 'ctr4h' (against 4h), 'ny', 'fri', 'all' (every trade)
    beAt: float = 1.0           # move SL to entry once the trade has reached this many R
    maxBars: int = 0            # >0: hard exit at market after this many bars (8 = 2h on 15m) — day trading
    vpTargetMin: float = 2.0    # volume-profile TP accepted between vpTargetMin..vpTargetMax R
    vpTargetMax: float = 5.0
    maxSlAtr: float = 0.0       # >0: SL never wider than this many ATR from entry (tight stop, day trading)
    maxSlUsd: float = 0.0       # >0: SL never wider than this many $ (10 pips = $1)
    skipSess: tuple = ()        # no new entries in these sessions, e.g. ('Asia',)
    asiaLv: bool = False        # add last Asian session high/low to the profile levels (targets / vpLevel)
    asiaSetups: bool = False    # setup: sweep of the Asian high/low rejected on volume (London/NY)
    asiaVol: float = 1.5        # volume (x session) needed for the Asian-sweep setup


def run(b: pd.DataFrame, p: P = P()) -> pd.DataFrame:
    O, H, L, C = (b[c].values for c in ("open", "high", "low", "close"))
    vw, up, lo, atr = b.vw.values, b.upB.values, b.loB.values, b.atr.values
    rvol, vI, rsi, rma_ = b.rvol.values, b.vIntra.values, b.rsi.values, b.rsiMa.values
    bias, gvz, sess = b.bias.values, b.gvzPct.values, b.sess.values
    thrRev = b.thrRev.values if p.adaptive else None
    thrRsi = b.thrRsi.values if p.adaptive else None
    t = b.index
    n = len(b)
    tr_up = b[f'trendUp{p.trend}'].values if p.trend else None
    aL = b[p.allow + 'L'].values if p.allow else None
    aS = b[p.allow + 'S'].values if p.allow else None
    atrRel = b.atr_rel.values if p.maxAtrRel else None
    if p.beCrit:
        atrRel = b.atr_rel.values
    up4 = b.up4h.values if (p.force4h or p.beCrit) else None
    dow = (b.index + pd.Timedelta(hours=3)).dayofweek.values if (p.noFriday or p.beCrit) else None
    useVP = p.vpLevel > 0 or p.vpSetups or p.vpTarget
    if useVP:
        pPOC, pVAH, pVAL = b.pPOC.values, b.pVAH.values, b.pVAL.values
        LV = np.column_stack([pPOC, pVAH, pVAL] + [b[f"nk{k}"].values for k in range(5)]
                             + ([b.asiaH.values, b.asiaL.values] if p.asiaLv else []))
    if p.asiaSetups:
        aH, aLo = b.asiaH.values, b.asiaL.values
    eq = p.capital
    trades = []
    pos = 0
    bZ = bZl = sZ = sZh = np.nan
    bB = sB = -1
    for i in range(1, n):
        # ── manage open position (exits intrabar, Pine OHLC path) ──
        if pos != 0 and i > eBar:
            r = r0
            exit_px = None
            o = O[i]
            # gap through stop/target at the open
            if (pos == 1 and o <= sP) or (pos == -1 and o >= sP):
                exit_px, why = o, "sl"
            elif (pos == 1 and o >= tP) or (pos == -1 and o <= tP):
                exit_px, why = o, "tp"
            else:
                hi_first = abs(H[i] - o) < abs(L[i] - o)
                seq = (H[i], L[i]) if hi_first else (L[i], H[i])
                for px in seq:
                    if pos == 1 and px == L[i] and L[i] <= sP: exit_px, why = sP, "sl"; break
                    if pos == 1 and px == H[i] and H[i] >= tP: exit_px, why = tP, "tp"; break
                    if pos == -1 and px == H[i] and H[i] >= sP: exit_px, why = sP, "sl"; break
                    if pos == -1 and px == L[i] and L[i] <= tP: exit_px, why = tP, "tp"; break
            maxR = max(maxR, (H[i] - eP) / r if pos == 1 else (eP - L[i]) / r)
            if exit_px is None and risky and maxR >= p.beAt:
                sP = max(sP, eP) if pos == 1 else min(sP, eP)          # break-even from the next bar
            if exit_px is None and p.tsBars > 0 and i - eBar >= p.tsBars and maxR < 0.5:
                exit_px, why = C[i], "time"
            if exit_px is None and p.maxBars > 0 and i - eBar >= p.maxBars:
                exit_px, why = C[i], "max2h"
            if exit_px is not None:
                pnl_px = (exit_px - eP) * pos - p.spread
                pnl = pnl_px * qty
                eq += pnl
                if why == "sl" and abs(exit_px - eP) < 1e-9:
                    why = "be"
                trades.append(dict(entry=t[eBar], exit=t[i], setup=tag, sess=sess[eBar], dir=pos,
                                   R=pnl_px / r, pnl=pnl, why=why, vIntra=vI_e, risky=risky, stop=r, tpR=abs(tP - eP) / r))
                pos = 0

        # ── RSI zones ──
        xUp = rsi[i] > rma_[i] and rsi[i - 1] <= rma_[i - 1]
        xDn = rsi[i] < rma_[i] and rsi[i - 1] >= rma_[i - 1]
        if xUp: bZ, bZl, bB = C[i], L[i], i
        if xDn: sZ, sZh, sB = C[i], H[i], i
        if not np.isnan(bZ) and (i - bB > p.retestMax or C[i] < bZl): bZ = np.nan
        if not np.isnan(sZ) and (i - sB > p.retestMax or C[i] > sZh): sZ = np.nan

        if pos != 0 or np.isnan(atr[i]) or np.isnan(rsi[i]):
            continue
        if p.useGvz and not np.isnan(gvz[i]) and gvz[i] >= 90:
            continue

        okV = not np.isnan(vI[i])
        if p.adaptive:
            spike = okV and not np.isnan(thrRev[i]) and vI[i] >= thrRev[i] and rvol[i] >= p.rvolSpike
            rsiVol = okV and not np.isnan(thrRsi[i]) and vI[i] >= thrRsi[i]
        else:
            spike = okV and rvol[i] >= p.rvolSpike and vI[i] >= p.minVIntra
            rsiVol = okV and vI[i] >= p.rsiMinV
        bull, bear = C[i] > O[i], C[i] < O[i]
        revL = spike and L[i] < lo[i] and C[i] > lo[i] and bull
        revS = spike and H[i] > up[i] and C[i] < up[i] and bear
        contL = spike and C[i] > up[i] and C[i - 1] <= up[i - 1] and bull
        contS = spike and C[i] < lo[i] and C[i - 1] >= lo[i - 1] and bear
        rsiL = (not np.isnan(bZ) and i - bB >= 2 and L[i] <= bZ and C[i] > bZ and bull
                and rsi[i] > rma_[i] and rsi[i] > 50 and rsiVol)
        rsiS = (not np.isnan(sZ) and i - sB >= 2 and H[i] >= sZ and C[i] < sZ and bear
                and rsi[i] < rma_[i] and rsi[i] < 50 and rsiVol)
        if not p.useRsi: rsiL = rsiS = False
        if not p.useVwap: revL = revS = contL = contS = False
        vaRL = vaRS = vaBL = vaBS = False
        if p.vpSetups and not np.isnan(pVAH[i]):
            vok = okV and vI[i] >= p.vpVol
            vaRS = vok and H[i] > pVAH[i] and C[i] < pVAH[i] and bear          # rejected above value
            vaRL = vok and L[i] < pVAL[i] and C[i] > pVAL[i] and bull          # rejected below value
            vaBL = vok and C[i] > pVAH[i] and C[i - 1] <= pVAH[i] and bull     # accepted above value
            vaBS = vok and C[i] < pVAL[i] and C[i - 1] >= pVAL[i] and bear     # accepted below value
            if p.vpRejOnly: vaBL = vaBS = False
        asRL = asRS = False
        if p.asiaSetups and not np.isnan(aH[i]) and sess[i] != "Asia":
            vok = okV and vI[i] >= p.asiaVol
            asRS = vok and H[i] > aH[i] and C[i] < aH[i] and bear        # Asian high swept, rejected
            asRL = vok and L[i] < aLo[i] and C[i] > aLo[i] and bull       # Asian low swept, rejected
        if p.vpOnlySetups:
            revL = revS = contL = contS = rsiL = rsiS = False
        longOk = not p.useMacro or bias[i] >= p.minAlign
        shortOk = not p.useMacro or -bias[i] >= p.minAlign
        if p.allow:
            longOk = longOk and bool(aL[i]); shortOk = shortOk and bool(aS[i])
        if p.trend and not np.isnan(tr_up[i]):
            if p.rsiOnlyTrend:
                rsiL = rsiL and tr_up[i] == 1; rsiS = rsiS and tr_up[i] == 0
            else:
                longOk = longOk and tr_up[i] == 1; shortOk = shortOk and tr_up[i] == 0
        d = 0
        if longOk and (revL or contL or rsiL or vaRL or vaBL or asRL):
            d = 1
            tag = "REV" if revL else "CONT" if contL else "RSI" if rsiL else "VA-REJ" if vaRL else "VA-ACC" if vaBL else "ASIA-SWP"
            sl = (L[i] if (revL or vaRL or asRL) else min(L[i], vw[i]) if contL else min(L[i], bZl) if rsiL
                  else min(L[i], pVAH[i])) - atr[i] * p.slBufAtr
            sl = min(sl, C[i] - atr[i] * 0.3)
        elif shortOk and (revS or contS or rsiS or vaRS or vaBS or asRS):
            d = -1
            tag = "REV" if revS else "CONT" if contS else "RSI" if rsiS else "VA-REJ" if vaRS else "VA-ACC" if vaBS else "ASIA-SWP"
            sl = (H[i] if (revS or vaRS or asRS) else max(H[i], vw[i]) if contS else max(H[i], sZh) if rsiS
                  else max(H[i], pVAL[i])) + atr[i] * p.slBufAtr
            sl = max(sl, C[i] + atr[i] * 0.3)
        if d and p.maxAtrRel and not np.isnan(atrRel[i]) and atrRel[i] > p.maxAtrRel:
            d = 0
        if d and p.force4h and not np.isnan(up4[i]) and (up4[i] == 1) != (d == 1):
            d = 0
        if d and p.noFriday and dow[i] == 4:
            d = 0
        if d and p.skipNY and sess[i] == "NewYork" and (p.skipNY == "all" or tag.startswith("VA")):
            d = 0
        if d and p.skipSess and sess[i] in p.skipSess:
            d = 0
        if d and (p.maxSlAtr > 0 or p.maxSlUsd > 0):
            cap = min(x for x in (atr[i] * p.maxSlAtr if p.maxSlAtr > 0 else np.inf,
                                  p.maxSlUsd if p.maxSlUsd > 0 else np.inf))
            if abs(C[i] - sl) > cap:
                sl = C[i] - d * cap
        if d and p.vpLevel > 0:
            ref = C[i] if tag in ("CONT", "VA-ACC") else (L[i] if d == 1 else H[i])
            lv = LV[i][~np.isnan(LV[i])]
            if lv.size == 0 or np.abs(lv - ref).min() / atr[i] > p.vpLevel:
                d = 0
        if d:
            risk = abs(C[i] - sl)
            qty = np.floor(eq * p.riskPct / 100 / risk) if risk > 0 else 0
            if qty >= 1:
                pos, eP, sP, eBar, maxR, vI_e, r0 = d, C[i], sl, i, 0.0, vI[i], risk
                crit = {"vol": not np.isnan(atrRel[i]) and atrRel[i] > 1.2 if p.beCrit else False,
                        "ctr4h": (not np.isnan(up4[i])) and ((up4[i] == 1) != (d == 1)) if p.beCrit else False,
                        "ny": sess[i] == "NewYork", "fri": dow[i] == 4 if p.beCrit else False, "all": True}
                risky = any(crit[c] for c in p.beCrit)
                tP = C[i] + d * risk * p.targetR
                if p.vpTarget:
                    lv = LV[i][~np.isnan(LV[i])]
                    ahead = (lv - C[i]) * d / risk                      # in R, in trade direction
                    ok = ahead[(ahead >= p.vpTargetMin) & (ahead <= p.vpTargetMax)]
                    if ok.size:
                        tP = C[i] + d * risk * ok.min()
                if d == 1: bZ = np.nan
                else: sZ = np.nan
    return pd.DataFrame(trades)


def stats(tr: pd.DataFrame, capital=25000.0) -> dict:
    if tr.empty:
        return dict(trades=0, win=0, pf=np.nan, ret=0.0, dd=0.0, R=0.0)
    eq = capital + tr.pnl.cumsum()
    peak = np.maximum.accumulate(np.r_[capital, eq.values])[1:]
    gross_w, gross_l = tr.pnl[tr.pnl > 0].sum(), -tr.pnl[tr.pnl < 0].sum()
    return dict(trades=len(tr), win=round((tr.pnl > 0).mean() * 100, 1),
                pf=round(gross_w / gross_l, 2) if gross_l else np.inf,
                ret=round((eq.iloc[-1] / capital - 1) * 100, 1),
                dd=round(((peak - eq.values) / peak).max() * 100, 1),
                R=round(tr.R.sum(), 1))
