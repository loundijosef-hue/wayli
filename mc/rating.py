"""The rating engine: turns a raw setup + market context into a grade.

Grade ladder:  NO TRADE < BBB < A < AA < AAA

Step 1  Direction:  does the setup agree with the macro bias?
        (real yields, DXY, news, COT, seasonality, lead-lag → weighted bias −1..+1)
Step 2  Regime fit: does the setup type fit the market regime?
        positive gamma  → reversal setups fit, continuation downgraded
        negative gamma  → continuation fits, reversal downgraded
        session-volume history: if spikes in this session usually continue (≥60%),
        reversals are downgraded; if they usually reverse (≤40%), continuations are
Step 3  Setup quality: VWAP stretch / volume confirmation
Step 4  Stress:     GVZ in top 10% of the year or wide options spreads → downgrade
Step 5  Track record: strategy failed its 80/20 test → downgrade
"""
from __future__ import annotations

LADDER = ["NO TRADE", "BBB", "A", "AA", "AAA"]


def _base_grade(align: float) -> str:
    if align >= 0.5:
        return "AAA"
    if align >= 0.3:
        return "AA"
    if align >= 0.1:
        return "A"
    if align >= -0.15:
        return "BBB"
    return "NO TRADE"


def setup_type(strategy: str | None) -> str:
    s = (strategy or "").lower()
    if "revers" in s or "fade" in s:
        return "reversal"
    if "contin" in s or "breakout" in s or "trend" in s or "retest" in s:
        return "continuation"   # RSI retest = pullback with momentum → trend-type
    return "other"


def grade_signal(sig: dict, ctx: dict, track_record: dict | None = None) -> dict:
    side = 1 if sig["side"].lower() == "buy" else -1
    mods = ctx.get("modules", {})
    reasons, notches = [], 0

    # 1. direction
    align = ctx.get("bias", 0) * side
    grade = _base_grade(align)
    reasons.append(f"macro bias {ctx.get('bias', 0):+.2f} ({ctx.get('bias_rating', '?')}) → "
                   f"{'with' if align > 0.1 else 'against' if align < -0.1 else 'neutral to'} the trade → {grade}")
    if grade == "NO TRADE":
        return {"grade": grade, "align": align, "reasons": reasons}

    # 2. regime fit
    st = setup_type(sig.get("strategy"))
    gm = mods.get("Dealer gamma (GLD est.)")
    if gm and st != "other":
        fits = (gm["regime"] == "positive") == (st == "reversal")
        if not fits:
            notches -= 1
        reasons.append(f"{gm['regime']} gamma {'fits' if fits else 'conflicts with'} a {st} setup"
                       + ("" if fits else " → −1"))
    sv = mods.get("Session volume")
    sess = sig.get("session")
    if sv and sess and st != "other":
        s_stats = sv.get("spike_stats", {}).get(sess)
        if s_stats and s_stats["spikes"] >= 5:
            cr = s_stats["continuation_rate"]
            if st == "reversal" and cr >= 0.6:
                notches -= 1
                reasons.append(f"{sess} volume spikes usually continue ({cr:.0%}) → reversal −1")
            elif st == "continuation" and cr <= 0.4:
                notches -= 1
                reasons.append(f"{sess} volume spikes usually reverse ({1 - cr:.0%}) → continuation −1")
            else:
                reasons.append(f"{sess} spike history ({cr:.0%} continue) supports the setup")

    is_retest = "retest" in (sig.get("strategy") or "").lower()
    # 3. setup quality (VWAP + volume)
    z, rvol = sig.get("vwap_z"), sig.get("rvol")
    if st == "reversal" and z is not None and abs(float(z)) < 1.5:
        notches -= 1
        reasons.append(f"only {abs(float(z)):.1f}σ from VWAP — not stretched enough for a fade → −1")
    if st == "continuation" and not is_retest and rvol is not None and float(rvol) < 1.5:
        notches -= 1
        reasons.append(f"volume {float(rvol):.1f}× — breakout lacks participation → −1")

    # 3b. session volume (backtest 2026-11-28: <2× lost money, ≥2.5× was the edge)
    vs = sig.get("v_session")
    is_retest = "retest" in (sig.get("strategy") or "").lower()
    v_min = 1.2 if is_retest else 2.5
    if vs is not None:
        vs = float(vs)
        if vs < v_min:
            notches -= 1
            reasons.append(f"volume only {vs:.1f}× the session average (edge starts at {v_min}×) → −1")
        else:
            reasons.append(f"volume {vs:.1f}× the session average — matches the winning profile")

    # 3c. bank / psychological level (backtest: on-level setups won 54% vs 43%)
    ld = sig.get("level_dist_atr")
    if ld is not None and float(ld) <= 0.5:
        notches += 1
        kind = {"100": "psychological $100", "50": "psychological $50"}.get(str(sig.get("level_type")), "bank $25")
        reasons.append(f"sits on {kind} level {float(sig.get('level', 0)):,.0f} ({float(ld):.2f} ATR) → +1")

    # 4. stress
    vol = mods.get("Volatility (GVZ)")
    if vol and vol.get("percentile", 0) >= 0.9:
        notches -= 1
        reasons.append(f"GVZ in top {1 - vol['percentile']:.0%} of its year — stressed market → −1")
    sp = mods.get("Options bid-ask spread")
    if sp and sp.get("spread_pct") and sp["spread_pct"] >= 8:
        notches -= 1
        reasons.append(f"options spreads wide ({sp['spread_pct']:.1f}%) — uncertainty → −1")

    # 5. track record (80/20)
    if track_record and track_record.get("n", 0) >= 30:
        if track_record.get("passed"):
            reasons.append(f"strategy passed its 80/20 test (n={track_record['n']})")
        else:
            notches -= 1
            reasons.append(f"strategy has NOT passed its 80/20 test (n={track_record['n']}) → −1")

    idx = min(len(LADDER) - 1, max(0, LADDER.index(grade) + notches))
    final = LADDER[idx]
    return {"grade": final, "align": align, "setup": st, "reasons": reasons}
