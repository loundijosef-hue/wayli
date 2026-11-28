"""Market context engine — every module returns a score and an explanation.

kind = "direction" → votes bullish(+)/bearish(−) for gold, feeds the composite bias
kind = "regime"    → decides WHICH strategy fits (reversal vs continuation)
kind = "stress"    → decides HOW MUCH to trust / risk

All data sources are free: Yahoo Finance, FRED, CFTC, ForexFactory calendar.
"""
from __future__ import annotations
import io
import json
import math
import time
from datetime import datetime, timezone, timedelta

import httpx
import numpy as np
import pandas as pd

from .config import ROOT

CTX_PATH = ROOT / "data" / "context.json"


def _yf(ticker, period, interval="1d"):
    import yfinance as yf
    h = yf.Ticker(ticker).history(period=period, interval=interval)
    if h.empty:
        raise RuntimeError(f"no data for {ticker}")
    h.index = h.index.tz_convert("UTC") if h.index.tz is not None else h.index.tz_localize("UTC")
    return h


def _mod(name, kind, score, weight, detail, **extra):
    return {"name": name, "kind": kind, "score": float(np.clip(score, -1, 1)),
            "weight": weight, "detail": detail, **extra}


# ── 1. Real yields (US 10y TIPS) ─────────────────────────────────────────
def real_yields():
    csv = httpx.get("https://fred.stlouisfed.org/graph/fredgraph.csv?id=DFII10",
                    timeout=20, follow_redirects=True).text
    s = pd.read_csv(io.StringIO(csv), na_values=".").dropna().iloc[:, 1].astype(float)
    last, chg_bp = s.iloc[-1], (s.iloc[-1] - s.iloc[-6]) * 100
    return _mod("Real yields (10y TIPS)", "direction", -chg_bp / 10, 3,
                f"{last:.2f}% · {chg_bp:+.0f}bp over 5 days → "
                + ("falling = gold-supportive" if chg_bp < 0 else "rising = gold headwind"),
                value=last, change_bp=chg_bp)


# ── 2. Dollar (DXY) ──────────────────────────────────────────────────────
def dollar():
    h = _yf("DX-Y.NYB", "1mo")["Close"]
    chg = (h.iloc[-1] / h.iloc[-6] - 1) * 100
    return _mod("US dollar (DXY)", "direction", -chg / 1.0, 2,
                f"{h.iloc[-1]:.2f} · {chg:+.2f}% over 5 days → "
                + ("weaker dollar = gold-supportive" if chg < 0 else "stronger dollar = gold headwind"),
                value=float(h.iloc[-1]), change_pct=chg)


# ── 3. Macro news (scored releases, last 7 days, decaying) ───────────────
def macro_news():
    from . import journal
    rows = journal.recent_news_scores(days=7)
    if not rows:
        return _mod("Macro news", "direction", 0, 2, "no scored high-impact releases in the last 7 days")
    now = datetime.now(timezone.utc)
    num = den = 0.0
    parts = []
    for r in rows:
        age = (now - datetime.fromisoformat(r["ts"])).total_seconds() / 86400
        w = r["weight"] * math.exp(-age / 3)          # half-life ≈ 2 days
        num += w * r["score"]
        den += w
        parts.append(f"{r['title']} {r['score']:+d}")
    return _mod("Macro news", "direction", num / den if den else 0, 2, " · ".join(parts[:5]))


# ── 4. COT positioning (managed money, COMEX gold) ───────────────────────
def cot():
    rows = httpx.get("https://publicreporting.cftc.gov/resource/72hh-3qpy.json",
                     params={"cftc_contract_market_code": "088691",
                             "$order": "report_date_as_yyyy_mm_dd DESC", "$limit": 156},
                     timeout=20).json()
    df = pd.DataFrame(rows)
    net = (df["m_money_positions_long_all"].astype(float)
           - df["m_money_positions_short_all"].astype(float))
    pct = float((net <= net.iloc[0]).mean())          # percentile vs last 3 years
    wk = net.iloc[0] - net.iloc[1]
    if pct >= 0.9:
        s, why = -1, "crowded long — reversal risk"
    elif pct >= 0.8:
        s, why = -0.5, "heavy long"
    elif pct <= 0.1:
        s, why = 1, "washed-out — room to buy"
    elif pct <= 0.2:
        s, why = 0.5, "light positioning"
    else:
        s, why = 0.3 * np.sign(wk), "neutral zone, following weekly flow"
    return _mod("COT managed money", "direction", s, 1,
                f"net {net.iloc[0]:,.0f} ({pct:.0%} percentile 3y) · week {wk:+,.0f} → {why}"
                f" · report {df['report_date_as_yyyy_mm_dd'].iloc[0][:10]}",
                percentile=pct)


# ── 5. Seasonality (same month / same quarter across years) ──────────────
def seasonality():
    px = _yf("GC=F", "max")["Close"]
    m = px.resample("ME").last().pct_change().dropna() * 100
    q = px.resample("QE").last().pct_change().dropna() * 100
    now = datetime.now(timezone.utc)
    same_m = m[m.index.month == now.month]
    same_q = q[q.index.quarter == (now.month - 1) // 3 + 1]
    pos = float((same_m > 0).mean())
    score = (pos - 0.5) * 4 if len(same_m) >= 8 else 0
    qtable = {str(i.year): round(float(v), 2) for i, v in same_q.tail(12).items()}
    return _mod("Seasonality", "direction", score, 0.5,
                f"{now:%B}: up in {pos:.0%} of {len(same_m)} years, avg {same_m.mean():+.2f}% · "
                f"Q{(now.month - 1) // 3 + 1} avg {same_q.mean():+.2f}%",
                quarter_by_year=qtable)


# ── 6. Lead-lag & correlation (who moves first?) ─────────────────────────
LEADERS = {"DXY": "DX-Y.NYB", "Silver": "SI=F", "USDJPY": "JPY=X", "US10Y": "^TNX"}


def lead_lag():
    g = _yf("GC=F", "60d", "60m")["Close"].pct_change()
    table, score_num, score_den = [], 0.0, 0.0
    for name, t in LEADERS.items():
        try:
            x = _yf(t, "60d", "60m")["Close"].pct_change()
        except Exception:
            continue
        df = pd.concat([g.rename("g"), x.rename("x")], axis=1).dropna()
        if len(df) < 100:
            continue
        corr0 = df["g"].corr(df["x"])
        lags = {k: df["g"].corr(df["x"].shift(k)) for k in (1, 2, 3)}
        k_best = max(lags, key=lambda k: abs(lags[k]))
        c_best = lags[k_best]
        recent = float(df["x"].iloc[-k_best:].sum() * 100)
        table.append({"asset": name, "same_hour_corr": round(corr0, 2),
                      "best_lead_h": k_best, "lead_corr": round(c_best, 2),
                      "last_move_pct": round(recent, 2)})
        if abs(c_best) >= 0.08:                          # only meaningful leaders vote
            score_num += np.sign(c_best) * np.sign(recent) * abs(c_best)
            score_den += abs(c_best)
    s = score_num / score_den if score_den else 0
    lead = max(table, key=lambda r: abs(r["lead_corr"]), default=None)
    detail = (f"strongest leader: {lead['asset']} ({lead['lead_corr']:+.2f} at {lead['best_lead_h']}h), "
              f"its last move {lead['last_move_pct']:+.2f}%") if lead else "insufficient data"
    return _mod("Lead-lag", "direction", s, 1, detail, table=table)


# ── 7. Dealer gamma (GLD options → gold levels) + options spread stress ──
def _bs_gamma(S, K, T, iv):
    if T <= 0 or iv <= 0:
        return 0.0
    d1 = (math.log(S / K) + 0.5 * iv * iv * T) / (iv * math.sqrt(T))
    return math.exp(-0.5 * d1 * d1) / math.sqrt(2 * math.pi) / (S * iv * math.sqrt(T))


def gamma_and_spread():
    import yfinance as yf
    gld = yf.Ticker("GLD")
    S = float(gld.history(period="5d")["Close"].iloc[-1])
    gold = float(_yf("GC=F", "5d")["Close"].iloc[-1])
    ratio = gold / S
    now = datetime.now(timezone.utc)
    by_strike: dict[float, float] = {}
    spreads = []
    for exp in gld.options:
        T = (datetime.fromisoformat(exp).replace(tzinfo=timezone.utc) - now).days / 365
        if T > 45 / 365:
            break
        ch = gld.option_chain(exp)
        for df, sign in ((ch.calls, 1), (ch.puts, -1)):
            for r in df.itertuples():
                if not r.openInterest or r.openInterest != r.openInterest:
                    continue
                gex = sign * _bs_gamma(S, r.strike, max(T, 1 / 365), r.impliedVolatility) \
                    * r.openInterest * 100 * S * S * 0.01
                by_strike[r.strike] = by_strike.get(r.strike, 0) + gex
                mid = (r.bid + r.ask) / 2
                if 7 / 365 <= T and abs(r.strike / S - 1) < 0.03 and mid > 0:
                    spreads.append((r.ask - r.bid) / mid)
    s = pd.Series(by_strike).sort_index()
    total = float(s.sum())
    cum = s.cumsum()
    flips = cum[(np.sign(cum) != np.sign(cum.shift()))].index[1:]
    flip = float(min(flips, key=lambda k: abs(k - S))) if len(flips) else None
    call_wall = float(s.idxmax())
    put_wall = float(s.idxmin())
    regime = "positive" if total > 0 else "negative"
    spread_pct = float(np.median(spreads) * 100) if spreads else None
    g = _mod("Dealer gamma (GLD est.)", "regime", 1 if total > 0 else -1, 0,
             f"{regime} gamma ({total / 1e6:+.1f}M$/1%) → "
             + ("dealers fade moves: mean-reversion favoured" if total > 0
                else "dealers chase moves: trend/continuation favoured")
             + (f" · flip ≈ {flip * ratio:,.0f}" if flip else ""),
             regime=regime, total_gex=total,
             levels={"gamma_flip": round(flip * ratio, 1) if flip else None,
                     "call_wall": round(call_wall * ratio, 1), "put_wall": round(put_wall * ratio, 1)},
             note="levels converted GLD→gold futures by price ratio; dealer side assumed (calls +, puts −)")
    sp = _mod("Options bid-ask spread", "stress", 0, 0,
              f"ATM GLD option spread {spread_pct:.1f}% of mid" if spread_pct else "n/a",
              spread_pct=spread_pct)
    return g, sp


# ── 8. Volatility (GVZ rule of 16 + percentile) ──────────────────────────
def volatility():
    gvz = _yf("^GVZ", "1y")["Close"]
    gold = float(_yf("GC=F", "5d")["Close"].iloc[-1])
    last = float(gvz.iloc[-1])
    pct = float((gvz <= last).mean())
    em_pct = last / 16
    return _mod("Volatility (GVZ)", "stress", 0, 0,
                f"GVZ {last:.1f} ({pct:.0%} of 1y range) → expected daily move ±{em_pct:.2f}% "
                f"≈ ±{gold * em_pct / 100:,.0f}$", gvz=last, percentile=pct,
                em_pct=em_pct, em_usd=gold * em_pct / 100)


# ── 9. Session volume: spikes → reversal or continuation? ────────────────
def session_of(hour_utc: int) -> str:
    return "Asia" if hour_utc < 7 or hour_utc >= 21 else "London" if hour_utc < 12 else "NewYork"


def session_volume():
    h = _yf("GC=F", "60d", "60m")
    h = h[h["Volume"] > 0].copy()
    h["session"] = [session_of(t.hour) for t in h.index]
    h["day"] = h.index.date
    sess = h.groupby(["day", "session"]).agg(vol=("Volume", "sum"), o=("Open", "first"),
                                             c=("Close", "last")).reset_index()
    order = {"Asia": 0, "London": 1, "NewYork": 2}
    sess["k"] = sess["session"].map(order)
    sess = sess.sort_values(["day", "k"]).reset_index(drop=True)
    sess["avg20"] = sess.groupby("session")["vol"].transform(lambda v: v.shift(1).rolling(20, 5).mean())
    sess["rvol"] = sess["vol"] / sess["avg20"]
    sess["ret"] = sess["c"] / sess["o"] - 1
    sess["next_ret"] = sess["ret"].shift(-1)
    spikes = sess[(sess["rvol"] >= 1.5) & sess["next_ret"].notna()]
    stats = {}
    for name, grp in spikes.groupby("session"):
        cont = float((np.sign(grp["ret"]) == np.sign(grp["next_ret"])).mean())
        stats[name] = {"spikes": int(len(grp)), "continuation_rate": round(cont, 2)}
    last = sess.dropna(subset=["rvol"]).iloc[-1]
    return _mod("Session volume", "regime", 0, 0,
                f"last session {last['session']} volume {last['rvol']:.1f}× its 20-day avg · "
                + " · ".join(f"{k}: spikes continue {v['continuation_rate']:.0%} (n={v['spikes']})"
                             for k, v in stats.items()),
                spike_stats=stats, last_session=last["session"], last_rvol=float(last["rvol"]))


MODULES = [real_yields, dollar, macro_news, cot, seasonality, lead_lag, volatility, session_volume]


def build_context() -> dict:
    mods, errors = [], {}
    for fn in MODULES:
        try:
            mods.append(fn())
        except Exception as e:
            errors[fn.__name__] = str(e)[:200]
    try:
        mods.extend(gamma_and_spread())
    except Exception as e:
        errors["gamma_and_spread"] = str(e)[:200]

    d = [m for m in mods if m["kind"] == "direction" and m["weight"] > 0]
    wsum = sum(m["weight"] for m in d)
    bias = sum(m["score"] * m["weight"] for m in d) / wsum if wsum else 0.0
    ctx = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "bias": round(bias, 3), "bias_rating": bias_rating(bias),
           "modules": {m["name"]: m for m in mods}, "errors": errors}
    CTX_PATH.parent.mkdir(parents=True, exist_ok=True)
    CTX_PATH.write_text(json.dumps(ctx, default=str, indent=1))
    from . import journal
    journal.save_context_snapshot(ctx)
    return ctx


def bias_rating(b: float) -> str:
    a = abs(b)
    side = "BULLISH" if b > 0 else "BEARISH"
    if a >= 0.5:
        return f"AAA {side}"
    if a >= 0.3:
        return f"AA {side}"
    if a >= 0.1:
        return f"A {side}"
    return "NEUTRAL"


def load_context(max_age_min: int = 30) -> dict:
    try:
        ctx = json.loads(CTX_PATH.read_text())
        age = datetime.now(timezone.utc) - datetime.fromisoformat(ctx["ts"])
        if age < timedelta(minutes=max_age_min):
            return ctx
    except Exception:
        pass
    return build_context()
