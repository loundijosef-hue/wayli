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


def event_block(e, hist, tz) -> str:
    k = key_of(e["title"])
    st = "⭐" * STARS.get(k, 1 if e.get("impact") == "Medium" else 2)
    t = e["dt"].astimezone(tz)
    lines = [f"{st} <b>{t:%H:%M}</b> {e['title']}",
             f"   forecast <b>{e.get('forecast') or '—'}</b> · previous {e.get('previous') or '—'}"]
    if k:
        what, rule = EXPLAIN[k]
        lines.append(f"   <i>{what}</i>")
        lines.append(f"   {rule}")
    lt = last_time(hist, e["title"], e["dt"].isoformat())
    if lt:
        lines.append(f"   ↩️ {lt}")
    return "\n".join(lines)


def news_flow(hist: dict, now, days: int) -> tuple[int, int, int]:
    up = dn = flat = 0
    cut = (now - timedelta(days=days)).isoformat()
    for rows in hist.values():
        for r in rows:
            if r["date"] >= cut and "score" in r:
                up += r["score"] == 1; dn += r["score"] == -1; flat += r["score"] == 0
    return up, dn, flat


def overview(hist, now, ctx=None) -> str:
    u7, d7, f7 = news_flow(hist, now, 7)
    u30, d30, f30 = news_flow(hist, now, 30)
    lines = ["🧭 <b>Macro overview for gold</b>",
             f"News reactions last 7 days: 🟢 {u7} · 🔴 {d7} · ⚪ {f7}   |   last 30 days: 🟢 {u30} · 🔴 {d30} · ⚪ {f30}"]
    if ctx:
        lines.append(f"Composite bias now: <b>{ctx['bias']:+.2f} → {ctx['bias_rating']}</b>")
        for x in ctx["modules"].values():
            if x["name"] in ("Real yields (10y TIPS)", "US dollar (DXY)", "COT managed money", "Volatility (GVZ)"):
                lines.append(f"• {x['name']}: {x['detail']}")
    tot = u30 + d30
    if tot >= 3:
        lean = "bullish" if u30 > d30 * 1.5 else "bearish" if d30 > u30 * 1.5 else "mixed"
        lines.append(f"Data flow has been <b>{lean}</b> for gold over the last month.")
    return "\n".join(lines)


def weekly_brief(events, hist, now, tz, ctx=None) -> str:
    ev = sorted(relevant(events), key=lambda e: e["dt"])
    by_day = defaultdict(list)
    for e in ev:
        by_day[e["dt"].astimezone(tz).strftime("%A %d %b")].append(e)
    top = [e for e in ev if STARS.get(key_of(e["title"]), 0) >= 3]
    out = [f"🗓 <b>GOLD — WEEK AHEAD</b> (times {tz.key if hasattr(tz, 'key') else 'UTC'})",
           "Key events: " + (", ".join(f"{e['title']} ({e['dt'].astimezone(tz):%a})" for e in top) if top else "no top-tier release this week"),
           ""]
    for day, es in by_day.items():
        out.append(f"<b>📅 {day}</b>")
        out += [event_block(e, hist, tz) for e in es]
        out.append("")
    if not ev:
        out.append("No high-impact USD events this week.")
    out.append(overview(hist, now, ctx))
    out.append("\n<i>Rule: no new entries 10 min before/after ⭐⭐⭐ releases; you get a warning 15–25 min before each one.</i>")
    return "\n".join(out)


def tomorrow_brief(events, hist, now, tz, ctx=None) -> str:
    tomorrow = (now.astimezone(tz) + timedelta(days=1)).date()
    today = now.astimezone(tz).date()
    ev = sorted([e for e in relevant(events) if e["dt"].astimezone(tz).date() == tomorrow], key=lambda e: e["dt"])
    done = sorted([e for e in relevant(events) if e["dt"].astimezone(tz).date() == today and e["dt"] <= now],
                  key=lambda e: e["dt"])
    out = [f"🔔 <b>TOMORROW — {tomorrow:%A %d %b}</b>"]
    if ev:
        out += [event_block(e, hist, tz) for e in ev]
        big = [e for e in ev if STARS.get(key_of(e["title"]), 0) >= 3]
        if big:
            out.append(f"\n⚠️ <b>Big day:</b> {', '.join(e['title'] for e in big)} — expect a spike; "
                       "no new entries 10 min before/after, consider smaller size or waiting for the reaction.")
    else:
        out.append("No high-impact USD news tomorrow — a normal technical day.")
    if done:
        out.append("\n<b>Today's releases</b>")
        for e in done:
            r = next((x for x in hist.get(e["title"], []) if x["date"] == e["dt"].isoformat()), {})
            rx = {1: "🟢 gold up", -1: "🔴 gold down", 0: "⚪ flat"}.get(r.get("score"), "reaction not scored yet")
            out.append(f"• {e['title']} (forecast {e.get('forecast') or '—'}): {rx}"
                       + (f" (DXY {r['dxy']:+.2f}%)" if r.get("dxy") is not None else ""))
    out.append("")
    out.append(overview(hist, now, ctx))
    return "\n".join(out)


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
