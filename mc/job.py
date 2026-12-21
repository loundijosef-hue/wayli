"""One pass of the job (mc/loop.py calls it every ~30 s inside GitHub Actions).  Run:  python -m mc.job

• Telegram commands: /balance, /accounts, /report, /help
• Briefings before London (06:45 UTC) and New York (12:45 UTC)
• Warnings 1h and 30 min before high-impact USD news · morning 'today' brief, auto-score 20 min after
• Tells you when an account's $ risk changed → update the TradingView input
• Sunday: week-ahead macro brief · Mon–Thu evening: tomorrow's news + today's reactions
  (mc/macro.py, history in state/macro_history.json links each release to the previous ones)
State lives in state/*.json and is committed back to the repo by the workflow.
"""
import json
import re
import time
import traceback
from datetime import datetime, timezone, timedelta
from pathlib import Path

import httpx

from . import news, journal, telegram, risk, macro
from .config import ROOT, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, load_config, BALANCES_PATH
from .context import build_context

STATE = ROOT / "state" / "state.json"
_SCORE_TRY: dict = {}          # last reaction-score attempt per event (throttle inside the loop)


def load_json(p: Path, default):
    try:
        return json.loads(p.read_text())
    except Exception:
        return default


def save_json(p: Path, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=1, sort_keys=True, default=str))


def once(state: dict, key: str) -> bool:
    """True the first time a key is seen (dedupe across runs)."""
    if key in state["sent"]:
        return False
    state["sent"][key] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return True


def account_risk_usd(acc: dict, policy: dict) -> float:
    st = risk.account_status(acc, policy)
    pct = acc.get("risk_pct", 0.5) * policy["modes"][st.mode]["risk_mult"]
    if st.braked:
        pct *= policy.get("peak_brake_mult", 0.5)
    base = st.size * pct / 100
    return round(min(base, st.buffer * policy["max_share_of_buffer"],
                     st.daily_room * policy["max_share_of_daily"]))


def accounts_text(cfg) -> str:
    lines = ["📒 <b>Accounts</b>"]
    total = sum(account_risk_usd(a, cfg["risk"]) for a in cfg["accounts"])
    cap = cfg["risk"].get("max_total_risk_usd")
    for a in cfg["accounts"]:
        st = risk.account_status(a, cfg["risk"])
        lines.append(f"<b>{a['id']}</b> ({a.get('role', '')}) balance ${a['balance']:,.0f} "
                     f"({(a['balance'] / a['size'] - 1) * 100:+.1f}%) · room ${st.buffer:,.0f} · "
                     f"risk/trade <b>${account_risk_usd(a, cfg['risk'])}</b>"
                     + (" · ⚠️ 3% below peak (half risk)" if st.braked else ""))
    lines.append(f"\nSame signal on all accounts = one bet: total ${total:,.0f}"
                 + (f" (cap ${cap:,.0f} — TradingView scales lots down if above)" if cap else ""))
    return "\n".join(lines)


HELP = ("🤖 <b>Commands</b> (answered within ~1 min)\n"
        "/week — this week's macro calendar for gold\n"
        "/today — today's news + gold bias\n"
        "/tomorrow — tomorrow's news\n"
        "/balance 25K 25150 — set an account balance\n"
        "/accounts — balances, room left, $ risk per trade\n"
        "/report — gold market report now\n"
        "/help — this list")


def handle_commands(state: dict, cfg: dict) -> bool:
    """Poll Telegram for new commands. Returns True if balances changed."""
    r = httpx.get(f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/getUpdates",
                  params={"offset": state.get("tg_offset", 0) + 1, "timeout": 0}, timeout=30).json()
    changed = False
    balances = load_json(BALANCES_PATH, {})
    for u in r.get("result", []):
        state["tg_offset"] = u["update_id"]
        msg = u.get("message") or {}
        if str(msg.get("chat", {}).get("id")) != str(TELEGRAM_CHAT_ID):
            continue                                   # ignore anyone else
        text = (msg.get("text") or "").strip()
        if text.startswith("/balance"):
            m = re.match(r"/balance\s+(\S+)\s+([\d.,]+)", text)
            acc = next((a for a in cfg["accounts"] if m and m.group(1).upper().replace("FP-", "") in a["id"]), None)
            if not m or not acc:
                telegram.send("Use: /balance 25K 25150")
                continue
            val = float(m.group(2).replace(",", ""))
            b = balances.setdefault(acc["id"], {})
            today = datetime.now(timezone.utc).date().isoformat()
            if b.get("day") != today:                  # first update of the day = daily-loss reference
                b["day"], b["day_start"] = today, val
            b["balance"] = val
            b["peak"] = max(b.get("peak", acc.get("peak", val)), val)
            changed = True
            telegram.send(f"✅ {acc['id']} balance set to ${val:,.0f}")
        elif text.startswith("/accounts"):
            telegram.send(accounts_text(load_config()))
        elif text.startswith("/report"):
            from .scheduler import format_report
            telegram.send(format_report(build_context(), "Gold market report"))
        elif text.startswith("/week") or text.startswith("/tomorrow") or text.startswith("/today"):
            ev = news.fetch_calendar()
            hist = load_json(macro.HIST, {})
            now = datetime.now(timezone.utc)
            f = macro.weekly_brief if text.startswith("/week") else macro.today_brief if text.startswith("/today") else macro.tomorrow_brief
            for part in macro.split(f(ev, hist, now, macro.tz_of(cfg), build_context())):
                telegram.send(part)
        elif text.startswith("/help") or text.startswith("/start"):
            telegram.send(HELP)
    if changed:
        save_json(BALANCES_PATH, balances)
    return changed


def check_risk_changes(state: dict, cfg: dict):
    last = state.setdefault("last_risk", {})
    msgs = []
    for a in cfg["accounts"]:
        now = account_risk_usd(a, cfg["risk"])
        if a["id"] in last and abs(last[a["id"]] - now) >= 1:
            msgs.append(f"• {a['id']}: ${last[a['id']]:,.0f} → <b>${now:,.0f}</b>")
        last[a["id"]] = now
    if msgs:
        telegram.send("⚙️ <b>Update your TradingView alert inputs</b> (risk $ per trade):\n" + "\n".join(msgs)
                      + "\n\nTradingView → Monte Christo Gold Signals → Settings → risk inputs.")


def run():
    state = load_json(STATE, {"sent": {}, "tg_offset": 0})
    state.setdefault("sent", {})
    now = datetime.now(timezone.utc)
    cfg = load_config()
    for s in state.get("news_scores", []):          # GitHub runners start empty → restore
        journal.add_news_score(s["ts"], s["title"], s["score"], s["weight"], "dxy_reaction")

    try:
        if handle_commands(state, cfg):
            cfg = load_config()
    except Exception:
        traceback.print_exc()
    try:
        check_risk_changes(state, cfg)
    except Exception:
        traceback.print_exc()

    ctx = None
    try:
        # briefings: first run after 06:40 / 12:40 UTC on weekdays
        for hh, mm, name in ((6, 40, "London"), (12, 40, "New York")):
            t0 = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
            if now.weekday() < 5 and t0 <= now < t0 + timedelta(hours=2) and once(state, f"brief{now:%Y%m%d}{name}"):
                from .scheduler import format_report
                ctx = ctx or build_context()
                telegram.send(format_report(ctx, f"{name} open briefing"))
    except Exception:
        traceback.print_exc()

    hist = load_json(macro.HIST, {})
    for sc in state.get("news_scores", []):          # seed the history with already-scored releases
        if not any(r["date"] == sc["ts"] and "score" in r for r in hist.get(sc["title"], [])):
            macro.set_reaction(hist, sc["title"], sc["ts"], sc["score"])
    events = []
    try:
        events = news.fetch_calendar()
        macro.update_history(hist, [e for e in events if e in macro.relevant(events)], now)
    except Exception:
        traceback.print_exc()
    try:
        for e in news.high_impact(events):
            k = f"{e['dt'].isoformat()}|{e['title']}"
            mins = (e["dt"] - now).total_seconds() / 60
            lock = cfg.get("news", {}).get("no_trade_min", 10)
            for lo, hi, tag, head in ((31, 62, "warn60", "⏰ in ~1 hour"), (0, 31, "warn30", "🚨 in ~30 min")):
                if lo < mins <= hi and once(state, tag + k):
                    t = e["dt"].astimezone(macro.tz_of(cfg))
                    telegram.send(f"{head}: <b>{e['title']}</b> at {t:%H:%M}\n"
                                  f"fc {e.get('forecast') or '—'} · prev {e.get('previous') or '—'} · "
                                  f"{macro.effect(macro.key_of(e['title'])) or 'high impact'}\n"
                                  f"🚫 No new trades {lock} min before → {lock} min after. Open trades: keep SL/TP.")
            if 20 <= -mins <= 24 * 60 and ("score" + k) not in state["sent"] \
                    and time.time() - _SCORE_TRY.get(k, 0) > 600:
                _SCORE_TRY[k] = time.time()
                r = news.market_reaction_score(e)
                if r and once(state, "score" + k):
                    journal.add_news_score(e["dt"].isoformat(), e["title"], r["score"], r["weight"], "dxy_reaction")
                    macro.set_reaction(hist, e["title"], e["dt"].isoformat(), r["score"], r["dxy_reaction_pct"])
                    hist_s = state.setdefault("news_scores", [])
                    hist_s.append({"ts": e["dt"].isoformat(), "title": e["title"], "score": r["score"], "weight": r["weight"]})
                    state["news_scores"] = hist_s[-40:]
                    word = {1: "🟢 +1 bullish gold", -1: "🔴 −1 bearish gold", 0: "⚪ 0 neutral"}[r["score"]]
                    telegram.send(f"📰 <b>{e['title']}</b> scored {word}\nDXY moved {r['dxy_reaction_pct']:+.2f}% in 15 min")
    except Exception:
        traceback.print_exc()

    # ── macro briefs ──
    try:
        tz = macro.tz_of(cfg)
        week_key = f"weekly{(now + timedelta(days=1)).isocalendar()[0]}-{(now + timedelta(days=1)).isocalendar()[1]}"
        upcoming = [e for e in events if e["dt"] > now]
        feed_rolled = bool(upcoming) and max(e["dt"] for e in events) > now + timedelta(days=3)
        sunday = now.weekday() == 6 and now.hour >= 17
        monday_fallback = now.weekday() == 0 and now.hour < 10
        if (sunday or monday_fallback) and feed_rolled and week_key not in state["sent"]:
            ctx = ctx or build_context()
            for part in macro.split(macro.weekly_brief(events, hist, now, tz, ctx)):
                telegram.send(part)
            once(state, week_key)
        local = now.astimezone(tz)
        if events and local.weekday() < 5 and cfg.get("news", {}).get("today_hour", 6) <= local.hour < 12 and once(state, f"today{local:%Y%m%d}"):
            ctx = ctx or build_context()
            for part in macro.split(macro.today_brief(events, hist, now, tz, ctx)):
                telegram.send(part)
        if now.weekday() in (0, 1, 2, 3) and now.hour >= 18 and once(state, f"tomorrow{now:%Y%m%d}"):
            ctx = ctx or build_context()
            txt = macro.tomorrow_brief(events, hist, now, tz, ctx)
            exp = cfg.get("tradingview", {}).get("alert_expires")
            if exp:
                days = (datetime.fromisoformat(str(exp)).date() - now.date()).days
                txt += f"\n\n✅ <b>System check</b>: job running · TradingView alert expires in {days} days ({exp})" \
                       "\nYou should also get the 🌅 London-open and 🗽 New-York-open messages from TradingView every weekday — if they stop, the alert is dead."
            for part in macro.split(txt):
                telegram.send(part)
    except Exception:
        traceback.print_exc()
    save_json(macro.HIST, hist)

    try:
        exp = cfg.get("tradingview", {}).get("alert_expires")
        if exp:
            days = (datetime.fromisoformat(str(exp)).date() - now.date()).days
            if days in (5, 2, 0) and now.hour >= 8 and once(state, f"tvexp{exp}{days}"):
                telegram.send(f"⏰ <b>TradingView alert expires {'TODAY' if days == 0 else f'in {days} days'}</b> ({exp})\n"
                              "TradingView → Alerts → Monte Christo — Gold Signals v4.3 → ⋯ → Restart / edit expiration.\n"
                              "Without it, no trade signals reach Telegram.")
    except Exception:
        traceback.print_exc()

    cutoff = (now - timedelta(days=8)).isoformat()
    state["sent"] = {k: v for k, v in state["sent"].items() if v >= cutoff}
    save_json(STATE, state)


if __name__ == "__main__":
    run()
