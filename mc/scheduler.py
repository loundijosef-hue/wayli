"""Background loop.  Run:  python -m mc.scheduler

• every 15 min      refresh the market context (all modules + composite bias)
• 06:45 / 12:45 UTC Telegram briefing before London / New York open
• 15 min before     high-impact USD news → "protect open trades" warning
• 20 min after      a release → auto-score it from the market's reaction (−1/0/+1)
"""
import time
import traceback
from datetime import datetime, timezone, timedelta

from . import news, journal, telegram
from .context import build_context, load_context

BRIEF_TIMES = {(6, 45): "London", (12, 45): "New York"}


def format_report(ctx: dict, title: str = "Gold market report") -> str:
    m = ctx["modules"]
    icon = lambda s: "🟢" if s > 0.15 else "🔴" if s < -0.15 else "⚪"
    lines = [f"📊 <b>{title}</b>",
             f"Composite bias: <b>{ctx['bias']:+.2f} → {ctx['bias_rating']}</b>", ""]
    lines.append("<b>Direction</b>")
    for x in m.values():
        if x["kind"] == "direction":
            lines.append(f"{icon(x['score'])} {x['name']} ({x['score']:+.2f}, w{x['weight']}): {x['detail']}")
    lines.append("\n<b>Regime</b>")
    for x in m.values():
        if x["kind"] == "regime":
            lines.append(f"• {x['name']}: {x['detail']}")
    gm = m.get("Dealer gamma (GLD est.)")
    if gm and gm.get("levels"):
        lv = gm["levels"]
        lines.append(f"• Levels: put wall {lv['put_wall']:,.0f} · flip {lv['gamma_flip'] or '—'}"
                     f" · call wall {lv['call_wall']:,.0f}")
    lines.append("\n<b>Stress</b>")
    for x in m.values():
        if x["kind"] == "stress":
            lines.append(f"• {x['name']}: {x['detail']}")
    gmr = (gm or {}).get("regime")
    if gmr:
        lines.append("\n<b>Playbook:</b> " + (
            "positive gamma → favour VWAP-band <b>reversals</b>, fade extremes toward VWAP"
            if gmr == "positive" else
            "negative gamma → favour <b>continuation</b> breakouts with volume, avoid fading"))
    if ctx.get("errors"):
        lines.append("\n⚠️ unavailable: " + ", ".join(ctx["errors"]))
    return "\n".join(lines)


def run():
    sent: set[str] = set()
    last_ctx = 0.0
    print("Monte Christo scheduler running…")
    while True:
        now = datetime.now(timezone.utc)
        try:
            if time.time() - last_ctx > 15 * 60:
                build_context()
                last_ctx = time.time()

            key = (now.hour, now.minute - now.minute % 5)
            if key in BRIEF_TIMES and f"brief{now:%Y%m%d}{key}" not in sent:
                telegram.send(format_report(load_context(), f"{BRIEF_TIMES[key]} open briefing"))
                sent.add(f"brief{now:%Y%m%d}{key}")

            events = news.high_impact(news.fetch_calendar())
            for e in events:
                k = f"{e['dt'].isoformat()}|{e['title']}"
                dt = e["dt"]
                if timedelta(0) < dt - now <= timedelta(minutes=15) and "warn" + k not in sent:
                    telegram.send(f"⚠️ <b>{e['title']}</b> in {int((dt - now).total_seconds() // 60)} min "
                                  f"(forecast {e.get('forecast') or '—'}, prev {e.get('previous') or '—'})\n"
                                  "No new entries. Protect open trades (BE or reduce).")
                    sent.add("warn" + k)
                if now - dt >= timedelta(minutes=20) and now - dt < timedelta(days=2) \
                        and not journal.news_scored(dt.isoformat(), e["title"]):
                    r = news.market_reaction_score(e)
                    if r:
                        journal.add_news_score(dt.isoformat(), e["title"], r["score"], r["weight"],
                                               "dxy_reaction", forecast=None)
                        word = {1: "🟢 +1 bullish gold", -1: "🔴 −1 bearish gold", 0: "⚪ 0 neutral"}[r["score"]]
                        telegram.send(f"📰 <b>{e['title']}</b> scored {word}\n"
                                      f"DXY reaction {r['dxy_reaction_pct']:+.2f}% in 15 min")
                        last_ctx = 0          # rebuild context with the new score
        except Exception:
            traceback.print_exc()
        time.sleep(60)


if __name__ == "__main__":
    run()
