"""SQLite journal: every signal, every alert, and what you actually did."""
import sqlite3
from datetime import datetime, timezone
from .config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS signals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT, ref TEXT, side TEXT, entry REAL, sl REAL, tp REAL,
    grade TEXT, strategy TEXT, gvz REAL, em_usd REAL, be_trigger REAL, blocked_by TEXT,
    vwap REAL, vwap_z REAL, rvol REAL, session TEXT
);
CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    signal_id INTEGER, account_id TEXT, lots REAL, risk_usd REAL,
    taken INTEGER DEFAULT 0, fill REAL, exit REAL, pnl_usd REAL,
    result_r REAL, status TEXT DEFAULT 'suggested', notes TEXT
);
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT, signal_id INTEGER, kind TEXT, text TEXT
);
"""


def conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    return c


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def add_signal(**s) -> int:
    with conn() as c:
        cur = c.execute(
            "INSERT INTO signals (ts, ref, side, entry, sl, tp, grade, strategy, gvz, em_usd,"
            " be_trigger, blocked_by, vwap, vwap_z, rvol, session)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (now(), s.get("ref"), s["side"], s["entry"], s["sl"], s.get("tp"), s["grade"],
             s.get("strategy"), s.get("gvz"), s.get("em_usd"), s.get("be_trigger"),
             s.get("blocked_by"), s.get("vwap"), s.get("vwap_z"), s.get("rvol"),
             s.get("session")))
        return cur.lastrowid


def add_trade(signal_id: int, account_id: str, lots: float, risk_usd: float):
    with conn() as c:
        c.execute("INSERT INTO trades (signal_id, account_id, lots, risk_usd) VALUES (?,?,?,?)",
                  (signal_id, account_id, lots, risk_usd))


def add_alert(signal_id, kind: str, text: str):
    with conn() as c:
        c.execute("INSERT INTO alerts (ts, signal_id, kind, text) VALUES (?,?,?,?)",
                  (now(), signal_id, kind, text))


def signal_by_ref(ref: str):
    with conn() as c:
        return c.execute("SELECT * FROM signals WHERE ref=? ORDER BY id DESC LIMIT 1",
                         (ref,)).fetchone()


def trades_for_signal(signal_id: int):
    with conn() as c:
        return c.execute("SELECT * FROM trades WHERE signal_id=?", (signal_id,)).fetchall()


# ── news scores & context snapshots ─────────────────────────────────────
EXTRA = """
CREATE TABLE IF NOT EXISTS news_scores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT, title TEXT, actual REAL, forecast REAL, score INTEGER,
    weight REAL, method TEXT, UNIQUE(ts, title)
);
CREATE TABLE IF NOT EXISTS context_snapshots (
    ts TEXT PRIMARY KEY, bias REAL, rating TEXT, json TEXT
);
"""


def _c():
    c = conn()
    c.executescript(EXTRA)
    return c


def add_news_score(ts: str, title: str, score: int, weight: float, method: str,
                   actual=None, forecast=None):
    with _c() as c:
        c.execute("INSERT OR REPLACE INTO news_scores (ts, title, actual, forecast, score, weight, method)"
                  " VALUES (?,?,?,?,?,?,?)", (ts, title, actual, forecast, score, weight, method))


def recent_news_scores(days: int = 7):
    from datetime import timedelta
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    with _c() as c:
        return [dict(r) for r in c.execute(
            "SELECT * FROM news_scores WHERE ts >= ? ORDER BY ts DESC", (since,))]


def news_scored(ts: str, title: str) -> bool:
    with _c() as c:
        return c.execute("SELECT 1 FROM news_scores WHERE ts=? AND title=?", (ts, title)).fetchone() is not None


def save_context_snapshot(ctx: dict):
    import json
    with _c() as c:
        c.execute("INSERT OR REPLACE INTO context_snapshots VALUES (?,?,?,?)",
                  (ctx["ts"], ctx["bias"], ctx["bias_rating"], json.dumps(ctx, default=str)))
