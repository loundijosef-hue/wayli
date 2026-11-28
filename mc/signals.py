"""Turns a raw signal into: blackout check → expected move → BE level → per-account lots → message."""
from . import risk, news, journal, rating, validation
from .config import load_config
from .volatility import live_expected_move, ExpectedMove


def breakeven_trigger(side: str, entry: float, sl: float, em: ExpectedMove | None, tm: dict) -> float:
    r = abs(entry - sl)
    dist = r * tm["breakeven_at_r"]
    if em:
        dist = min(dist, em.usd * tm["breakeven_at_em_frac"])
    return entry + dist if side == "buy" else entry - dist


def strategy_track_record(strategy: str | None) -> dict | None:
    if not strategy:
        return None
    base = strategy.split(" (")[0]
    with journal.conn() as c:
        rs = [r[0] for r in c.execute(
            "SELECT AVG(t.result_r) FROM trades t JOIN signals s ON s.id = t.signal_id "
            "WHERE t.taken = 1 AND t.result_r IS NOT NULL AND s.strategy LIKE ? "
            "GROUP BY s.id ORDER BY s.ts", (base + "%",))]
    rep = validation.out_of_sample_report(rs) if rs else None
    return {"n": len(rs), "passed": bool(rep and rep["passed"])} if rs else None


def process_signal(sig: dict, em: ExpectedMove | None = None, events: list | None = None,
                   ctx: dict | None = None) -> tuple[str, int]:
    cfg = load_config()
    policy, tm = cfg["risk"], cfg["trade_management"]
    side = sig["side"].lower()
    entry, sl, tp = float(sig["entry"]), float(sig["sl"]), sig.get("tp")
    stop_usd = abs(entry - sl)

    if em is None:
        try:
            em = live_expected_move()
        except Exception:
            em = None
    if events is None:
        try:
            events = news.fetch_calendar()
        except Exception:
            events = []

    if ctx is None:
        try:
            from .context import load_context
            ctx = load_context()
        except Exception:
            ctx = None
    if ctx:
        verdict = rating.grade_signal(sig, ctx, strategy_track_record(sig.get("strategy")))
        grade = verdict["grade"]
    else:
        grade = sig.get("grade", "A").upper()
        verdict = {"grade": grade, "reasons": ["market context unavailable — using TradingView grade"]}

    blocker = news.in_blackout(events, cfg["news"]["blackout_minutes"])
    nxt = news.next_high_impact(events)
    be = breakeven_trigger(side, entry, sl, em, tm)
    tradable = grade != "NO TRADE" and not blocker
    allocs = risk.allocate_all(cfg["accounts"], grade, stop_usd, policy) if tradable else []

    sid = journal.add_signal(ref=sig.get("ref"), side=side, entry=entry, sl=sl, tp=tp,
                             grade=grade, strategy=sig.get("strategy"),
                             gvz=em.gvz if em else None, em_usd=em.usd if em else None,
                             be_trigger=be, blocked_by=blocker["title"] if blocker else None,
                             vwap=sig.get("vwap"), vwap_z=sig.get("vwap_z"),
                             rvol=sig.get("rvol"), session=sig.get("session"))
    for a in allocs:
        if a.take:
            journal.add_trade(sid, a.account_id, a.lots, a.risk_usd)

    icon = {"AAA": "🟢", "AA": "🟢", "A": "🟡", "BBB": "🟠", "NO TRADE": "⛔"}.get(grade, "⚪")
    tp_f = float(tp) if tp else (entry + 3 * stop_usd if side == "buy" else entry - 3 * stop_usd)
    tp_usd = abs(tp_f - entry)
    sgn = 1 if side == "buy" else -1
    lines = [f"{icon} <b>GOLD SIGNAL #{sid} — Grade {grade}</b>",
             f"<b>{'🟩 BUY' if side == 'buy' else '🟥 SELL'} XAUUSD</b> @ market ≈ <b>{entry:.2f}</b>"]
    if blocker:
        lines.append(f"⛔ <b>NEWS BLACKOUT</b>: {blocker['title']} at {blocker['dt']:%H:%M} UTC — DO NOT ENTER")
    if grade == "NO TRADE":
        lines.append("⛔ <b>Filtered — no account should take this.</b>")

    # ── order tickets: one per account ───────────────────────────────────
    takers = [a for a in allocs if a.take]
    if takers:
        lines.append("")
        lines.append("🎫 <b>ORDERS</b>")
    acc_by_id = {a["id"]: a for a in cfg["accounts"]}
    for a in allocs:
        role = acc_by_id.get(a.account_id, {}).get("role", "")
        if not a.take:
            lines.append(f"▫️ {a.account_id} ({role}): <i>skip — {a.reason}</i>")
            continue
        reward = a.lots * tp_usd * policy["oz_per_lot"]
        lines.append(f"\n<b>{a.account_id}</b> ({role}) — <b>{a.lots:.2f} lots</b>")
        lines.append(f"   SL <code>{sl:.2f}</code>  ({-sgn * stop_usd:+.2f})  → −${a.risk_usd:,.0f} ({a.risk_pct_of_size:.2f}%)")
        lines.append(f"   TP <code>{tp_f:.2f}</code>  ({sgn * tp_usd:+.2f})  → +${reward:,.0f}")
        if a.notes:
            lines.append("   <i>" + " · ".join(a.notes) + "</i>")
    if takers:
        lines.append(f"\n<i>If your fill differs from {entry:.2f}, keep the distances: "
                     f"SL {-sgn * stop_usd:+.2f} · TP {sgn * tp_usd:+.2f} (R:R 1:{tp_usd / stop_usd:.1f}). "
                     f"No break-even — let it run to SL or TP.</i>")
        if tm.get("breakeven_at_r", 0) > 0:
            lines.append(f"🔒 Move SL to BE at {be:.2f}")

    # ── context ──────────────────────────────────────────────────────────
    lines.append("\n<b>Context</b>")
    if sig.get("strategy"):
        lines.append(f"Setup: {sig['strategy']}")
    if sig.get("v_session") is not None:
        lines.append(f"Volume: {float(sig['v_session']):.1f}× this {sig.get('session', '')} session's average"
                     + (f" · {float(sig['v_norm']):.1f}× its 20-day norm" if sig.get("v_norm") else ""))
    if sig.get("level") is not None:
        lines.append(f"Nearest level: {float(sig['level']):,.0f} (${sig.get('level_type', '25')}, "
                     f"{float(sig.get('level_dist_atr', 0)):.2f} ATR away)")
    if sig.get("vwap") is not None:
        z = float(sig.get("vwap_z", 0))
        lines.append(f"VWAP {float(sig['vwap']):.2f} · price {abs(z):.1f}σ {'above' if z > 0 else 'below'}")
    if em:
        lines.append(f"Expected daily move ±{em.usd:.0f}$ (GVZ {em.gvz:.1f}) — stop = {stop_usd / em.usd:.0%} of it")
    gm = (ctx or {}).get("modules", {}).get("Dealer gamma (GLD est.)")
    if gm and gm.get("levels"):
        lv = gm["levels"]
        lines.append(f"Gamma: put wall {lv['put_wall']:,.0f} · flip {lv['gamma_flip'] or '—'} · call wall {lv['call_wall']:,.0f}")
    lines.append("\n<b>Why this grade</b>")
    lines += [f"• {r}" for r in verdict["reasons"]]
    if nxt and not blocker:
        lines.append(f"\n📅 Next high-impact: {nxt['title']} {nxt['dt']:%a %H:%M} UTC")
    text = "\n".join(lines)
    journal.add_alert(sid, "signal", text)
    return text, sid


def process_event(evt: dict) -> str:
    """Follow-up alerts from TradingView: be | timestop | tp | sl."""
    kind = evt["type"]
    s = journal.signal_by_ref(evt.get("ref", ""))
    label = f"#{s['id']}" if s else f"ref {evt.get('ref')}"
    accts = ", ".join(t["account_id"] for t in journal.trades_for_signal(s["id"])) if s else "your accounts"
    msgs = {
        "be": f"🔒 <b>MOVE SL TO BREAKEVEN</b> — signal {label}\nAccounts: {accts}"
              + (f"\nNew SL = {s['entry']:.2f}" if s else ""),
        "timestop": f"⏱ <b>TIME STOP</b> — signal {label} hasn't reached 0.5R. Close or tighten.\nAccounts: {accts}",
        "tp": f"✅ <b>TP HIT</b> — signal {label}. Log the result in the dashboard.",
        "sl": f"❌ <b>SL HIT</b> — signal {label}. Log the result in the dashboard.",
    }
    text = msgs.get(kind, f"ℹ️ {kind}: {evt}")
    journal.add_alert(s["id"] if s else None, kind, text)
    return text
