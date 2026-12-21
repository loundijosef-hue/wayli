"""Macro calendar for gold: weekly brief (Sunday), tomorrow's reminder (every evening) and an
event history that links every release to the previous ones.

History lives in state/macro_history.json (committed back by the workflow):
  {title: [{date, forecast, previous, actual, score, dxy}, ...]}
The calendar feed has no 'actual' field, so a release's actual is filled in when the next
release of the same event shows it as 'previous'. The gold reaction (score) comes from the
DXY move 15 min after the release (mc.news.market_reaction_score, stored by the job).
"""
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .config import ROOT

HIST = ROOT / "state" / "macro_history.json"

# what each release is and how a surprise moves gold (gold-centric, one line each)
EXPLAIN = {
    "Non-Farm": ("US jobs created last month — the biggest monthly mover of gold",
                 "more jobs than forecast → strong economy, Fed stays tight → 🔴 gold"),
    "Unemployment Rate": ("share of Americans out of work",
                          "higher than forecast → weaker economy, rate cuts → 🟢 gold"),
    "Unemployment Claims": ("weekly new jobless claims",
                            "higher than forecast → 🟢 gold (weaker labour market)"),
    "Core CPI": ("consumer inflation without food & energy — the Fed's key worry",
                 "hotter than forecast → higher rates for longer → 🔴 gold"),
    "CPI": ("consumer inflation", "hotter than forecast → 🔴 gold (hawkish Fed)"),
    "Core PCE": ("the Fed's preferred inflation gauge", "hotter than forecast → 🔴 gold"),
    "PCE": ("inflation gauge used by the Fed", "hotter than forecast → 🔴 gold"),
    "PPI": ("producer (wholesale) inflation — leads CPI", "hotter than forecast → 🔴 gold"),
    "Retail Sales": ("US consumer spending", "stronger than forecast → 🔴 gold"),
    "ISM": ("business survey (above 50 = expansion)", "stronger than forecast → 🔴 gold"),
    "PMI": ("business survey (above 50 = expansion)", "stronger than forecast → 🔴 gold"),
    "GDP": ("US economic growth", "stronger than forecast → 🔴 gold"),
    "FOMC": ("Federal Reserve rate decision / minutes / press conference",
             "hawkish (fewer cuts) → 🔴 gold · dovish (more cuts) → 🟢 gold. Expect big spikes both ways"),
    "Federal Funds Rate": ("Fed interest-rate decision", "higher / fewer cuts than expected → 🔴 gold"),
    "Fed Chair": ("speech by the Fed Chair", "hawkish tone → 🔴 gold · dovish tone → 🟢 gold"),
    "JOLTS": ("job openings", "more openings than forecast → 🔴 gold"),
    "Consumer Confidence": ("consumer mood survey", "stronger than forecast → 🔴 gold (mild)"),
    "Consumer Sentiment": ("UoM consumer survey + inflation expectations", "higher inflation expectations → 🔴 gold"),
    "Durable Goods": ("orders for long-lasting goods", "stronger than forecast → 🔴 gold (mild)"),
    "ADP": ("private payrolls estimate (preview of NFP)", "more jobs than forecast → 🔴 gold"),
}
STARS = {"Non-Farm": 3, "Core CPI": 3, "CPI": 3, "FOMC": 3, "Federal Funds Rate": 3, "Fed Chair": 3,
         "Core PCE": 2, "PCE": 2, "ISM": 2, "Retail Sales": 2, "Unemployment Rate": 2, "PPI": 2, "GDP": 2,
         "JOLTS": 1, "ADP": 1, "PMI": 1, "Unemployment Claims": 1, "Consumer Confidence": 1,
         "Consumer Sentiment": 1, "Durable Goods": 1}


def key_of(title: str):
    best = None
    for k in EXPLAIN:
        if k.lower() in title.lower() and (best is None or len(k) > len(best)):
            best = k
    return best


def relevant(events):
    """High-impact USD events, plus medium ones that matter for gold."""
    return [e for e in events if e.get("impact") == "High"
            or (e.get("impact") == "Medium" and key_of(e["title"]))]


def num(x):
    m = re.search(r"-?\d+(\.\d+)?", str(x or ""))
    return float(m.group()) if m else None


def update_history(hist: dict, events, now):
    """Record past events; backfill the previous record's actual from this one's 'previous'."""
    for e in sorted(events, key=lambda e: e["dt"]):
        rows = hist.setdefault(e["title"], [])
        d = e["dt"].isoformat()
        rec = next((r for r in rows if r["date"] == d), None)
        if rec is None:
            rec = {"date": d, "forecast": e.get("forecast") or "", "previous": e.get("previous") or ""}
            rows.append(rec)
            rows.sort(key=lambda r: r["date"])
        rec["forecast"] = e.get("forecast") or rec.get("forecast", "")
        rec["previous"] = e.get("previous") or rec.get("previous", "")
        i = rows.index(rec)
        if i > 0 and rec["previous"] and not rows[i - 1].get("actual"):
            rows[i - 1]["actual"] = rec["previous"]
        del rows[:-12]
    return hist


def set_reaction(hist: dict, title: str, dt_iso: str, score: int, dxy=None):
    rows = hist.setdefault(title, [])
    rec = next((r for r in rows if r["date"] == dt_iso), None)
    if rec is None:
        rec = {"date": dt_iso}
        rows.append(rec)
        rows.sort(key=lambda r: r["date"])
    rec["score"] = score
    if dxy is not None:
        rec["dxy"] = round(dxy, 3)


def last_time(hist: dict, title: str, before_iso: str) -> str:
    """'Last time (30 Oct): actual 0.4% vs forecast 0.3% → hotter · gold reaction 🔴 (DXY +0.21%)'"""
    rows = [r for r in hist.get(title, []) if r["date"] < before_iso]
    if not rows:
        return ""
    r = rows[-1]
    dt = datetime.fromisoformat(r["date"])
    bits = [f"Last time ({dt:%d %b})"]
    if r.get("actual"):
        a, f = num(r["actual"]), num(r.get("forecast"))
        cmp = ""
        if a is not None and f is not None:
            cmp = " → above forecast" if a > f else " → below forecast" if a < f else " → in line"
        bits.append(f"actual {r['actual']} vs forecast {r.get('forecast') or '—'}{cmp}")
    if "score" in r:
        bits.append("gold reaction " + {1: "🟢 up", -1: "🔴 down", 0: "⚪ flat"}[r["score"]]
                    + (f" (DXY {r['dxy']:+.2f}% in 15 min)" if r.get("dxy") is not None else ""))
    trail = [x.get("actual") for x in rows[-4:] if x.get("actual")]
    if len(trail) >= 2:
        bits.append("trend " + " → ".join(trail))
    return ": ".join(bits[:1]) + " " + " · ".join(bits[1:]) if len(bits) > 1 else ""


def effect(k) -> str:
    """One short hint: what a beat (actual above forecast) does to gold."""
    if k in ("Unemployment Rate", "Unemployment Claims"):
        return "above fc → 🟢"
    if k in ("FOMC", "Fed Chair"):
        return "hawkish 🔴 · dovish 🟢"
    if k == "Federal Funds Rate":
        return "higher → 🔴"
    return "above fc → 🔴" if k else ""


def stars(e) -> str:
    return "⭐" * STARS.get(key_of(e["title"]), 1 if e.get("impact") == "Medium" else 2)


def event_line(e, hist, tz, with_day=False) -> str:
    """'⭐⭐⭐ 13:30 CPI m/m · fc 0.3% · prev 0.2% · above fc → 🔴 · last 🔴'"""
    k = key_of(e["title"])
    t = e["dt"].astimezone(tz)
    bits = [f"{stars(e)} <b>{t:%a %H:%M}</b>" if with_day else f"{stars(e)} <b>{t:%H:%M}</b>",
            f"{e['title']}"]
    tail = [f"fc {e['forecast']}"] if e.get("forecast") else []
    tail += [f"prev {e['previous']}"] if e.get("previous") else []
    if effect(k):
        tail.append(effect(k))
    last = [r for r in hist.get(e["title"], []) if r["date"] < e["dt"].isoformat() and "score" in r]
    if last:
        tail.append("last " + {1: "🟢", -1: "🔴", 0: "⚪"}[last[-1]["score"]])
    return " ".join(bits) + ("\n   " + " · ".join(tail) if tail else "")


def event_block(e, hist, tz) -> str:      # kept for /week detail compatibility
    return event_line(e, hist, tz)


def news_flow(hist: dict, now, days: int) -> tuple[int, int, int]:
    up = dn = flat = 0
    cut = (now - timedelta(days=days)).isoformat()
    for rows in hist.values():
        for r in rows:
            if r["date"] >= cut and "score" in r:
                up += r["score"] == 1; dn += r["score"] == -1; flat += r["score"] == 0
    return up, dn, flat


def bias_block(hist, now, ctx=None) -> str:
    """Short gold bias: verdict + DXY, real yields, COT, GVZ, news flow — one line each."""
    ic = lambda s: "🟢" if s > 0.15 else "🔴" if s < -0.15 else "⚪"
    out = []
    if ctx:
        b = ctx["bias"]
        word = "BULLISH" if "BULLISH" in ctx["bias_rating"] else "BEARISH" if "BEARISH" in ctx["bias_rating"] else "NEUTRAL"
        out.append(f"🧭 <b>Gold: {({'BULLISH': '🟢', 'BEARISH': '🔴'}).get(word, '⚪')} {word}</b> ({ctx['bias_rating'].split()[0]}, {b:+.2f})")
        m = ctx["modules"]
        d = m.get("US dollar (DXY)")
        if d and "change_pct" in d:
            out.append(f"{ic(d['score'])} DXY {d['value']:.2f} ({d['change_pct']:+.2f}% 5d)")
        y = m.get("Real yields (10y TIPS)")
        if y and "change_bp" in y:
            out.append(f"{ic(y['score'])} Real yields {y['value']:.2f}% ({y['change_bp']:+.0f}bp 5d)")
        c = m.get("COT managed money")
        if c and "percentile" in c:
            out.append(f"{ic(c['score'])} COT funds {c['percentile']:.0%} pct (3y)")
        v = m.get("Volatility (GVZ)")
        if v and "em_usd" in v:
            out.append(f"⚡ Expected daily move ±${v['em_usd']:,.0f} (GVZ {v['gvz']:.0f})")
    u7, d7, f7 = news_flow(hist, now, 7)
    if u7 + d7 + f7:
        out.append(f"📰 News last 7d: 🟢{u7} 🔴{d7} ⚪{f7}")
    return "\n".join(out)


overview = bias_block


def weekly_brief(events, hist, now, tz, ctx=None) -> str:
    ev = sorted(relevant(events), key=lambda e: e["dt"])
    out = [f"🗓 <b>GOLD — WEEK AHEAD</b> ({tz.key if hasattr(tz, 'key') else 'UTC'})", bias_block(hist, now, ctx), ""]
    day = None
    for e in ev:
        d = e["dt"].astimezone(tz).strftime("%a %d %b")
        if d != day:
            out.append(f"<b>📅 {d}</b>"); day = d
        out.append(event_line(e, hist, tz))
    if not ev:
        out.append("No high-impact USD news this week.")
    out.append("\n<i>⏰ You'll get alerts 1h and 30 min before every high-impact (red-folder) release.</i>")
    return "\n".join(out)


def day_brief(events, hist, now, tz, day, title, ctx=None) -> str:
    ev = sorted([e for e in relevant(events) if e["dt"].astimezone(tz).date() == day], key=lambda e: e["dt"])
    high = [e for e in ev if e.get("impact") == "High"]
    out = [f"{title} — {day:%a %d %b}</b>"]
    if ctx:
        out.append(bias_block(hist, now, ctx))
    out.append("")
    out += [event_line(e, hist, tz) for e in ev] or ["No high-impact USD news — normal technical day."]
    if high:
        win = ", ".join(dict.fromkeys(f"{e['dt'].astimezone(tz):%H:%M}" for e in high))
        out.append(f"\n🚫 <b>No-trade windows</b> around {win}")
    return "\n".join(out)


def today_brief(events, hist, now, tz, ctx=None) -> str:
    return day_brief(events, hist, now, tz, now.astimezone(tz).date(), "☀️ <b>TODAY", ctx)


def tomorrow_brief(events, hist, now, tz, ctx=None) -> str:
    tomorrow = (now.astimezone(tz) + timedelta(days=1)).date()
    txt = day_brief(events, hist, now, tz, tomorrow, "🔔 <b>TOMORROW", ctx)
    today = now.astimezone(tz).date()
    done = sorted([e for e in relevant(events) if e["dt"].astimezone(tz).date() == today and e["dt"] <= now],
                  key=lambda e: e["dt"])
    if done:
        rx = []
        for e in done:
            r = next((x for x in hist.get(e["title"], []) if x["date"] == e["dt"].isoformat()), {})
            rx.append(f"{e['title']} {({1: '🟢', -1: '🔴', 0: '⚪'}).get(r.get('score'), '…')}")
        txt += "\n\nToday: " + " · ".join(rx)
    return txt


def split(text: str, limit: int = 3900) -> list[str]:
    parts, cur = [], ""
    for line in text.split("\n"):
        if len(cur) + len(line) + 1 > limit:
            parts.append(cur); cur = ""
        cur += line + "\n"
    if cur.strip():
        parts.append(cur)
    return parts


def tz_of(cfg) -> ZoneInfo:
    try:
        return ZoneInfo(cfg.get("display_tz") or "UTC")
    except Exception:
        return ZoneInfo("UTC")
