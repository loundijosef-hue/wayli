from datetime import datetime, timedelta, timezone
import pytest

from mc import risk, news, validation
from mc.config import load_config
from mc.volatility import expected_move

CFG = load_config()
POLICY = CFG["risk"]
ACC = {a["id"]: a for a in CFG["accounts"]}


def test_rule_of_16():
    em = expected_move(34, 4000)
    assert em.pct == pytest.approx(2.125)
    assert em.usd == pytest.approx(85)


def test_lot_formula():
    # $125 risk, $12 stop → 125 / 1200 = 0.104 → 0.10 lots (rounded down)
    assert risk.lots_for_risk(125, 12, POLICY) == pytest.approx(0.10)


def test_account_roles_and_risk():
    # 25K main 1% of 25,000 = $250 → $12.40 stop → 0.20 lots
    a = risk.allocate(ACC["FP-25K"], "A", 12.4, POLICY)
    assert a.take and a.lots == 0.20
    # 10K sprint 1.5% = $150 → 0.12 lots
    assert risk.allocate(ACC["FP-10K"], "A", 12.4, POLICY).lots == 0.12
    # 100K recovery 0.5% = $500 → 0.40 lots, and BBB is refused
    assert risk.allocate(ACC["FP-100K"], "A", 12.4, POLICY).lots == 0.40
    assert not risk.allocate(ACC["FP-100K"], "BBB", 12.4, POLICY).take


def test_bbb_is_half_size():
    assert risk.allocate(ACC["FP-25K"], "BBB", 12.4, POLICY).lots == 0.10


def test_peak_brake_halves_risk():
    acc = dict(ACC["FP-25K"], peak=26000, balance=25000, day_start=25000)   # 3.8% below peak
    a = risk.allocate(acc, "A", 12.4, POLICY)
    assert a.lots == 0.10 and any("below peak" in n for n in a.notes)


def test_caps_protect_last_room():
    acc = dict(ACC["FP-10K"], balance=9150, day_start=9150, peak=9150)       # only $150 left
    a = risk.allocate(acc, "A", 12.4, POLICY)
    assert a.risk_usd <= 150 * 0.20 + 1e-6


def test_news_scoring_signs():
    assert news.score_release("CPI m/m", 0.5, 0.3)["score"] == -1          # hot CPI → bearish gold
    assert news.score_release("Non-Farm Employment Change", 90, 180)["score"] == 1
    assert news.score_release("Unemployment Rate", 4.4, 4.2)["score"] == 1
    assert news.score_release("Core PCE Price Index m/m", 0.2, 0.2)["score"] == 0


def test_blackout():
    t = datetime(2026, 12, 4, 13, 30, tzinfo=timezone.utc)
    ev = [{"title": "Non-Farm Employment Change", "impact": "High", "dt": t}]
    assert news.in_blackout(ev, 10, now=t - timedelta(minutes=5))
    assert not news.in_blackout(ev, 10, now=t - timedelta(minutes=30))


def test_80_20_and_monte_carlo():
    trades = [2, -1, -1, 2, -1, 2, -1, -1, 2, 2] * 10      # 50% win, 2R → +0.5R expectancy
    rep = validation.out_of_sample_report(trades)
    assert rep["test_20"]["n"] == 20 and rep["passed"]
    safe = validation.monte_carlo(trades, 0.5)
    risky = validation.monte_carlo(trades, 2.0, start_dd_pct=6)
    assert safe["p_breach"] < risky["p_breach"]


from mc import rating

CTX = {"bias": 0.4, "bias_rating": "AA BULLISH", "modules": {
    "Dealer gamma (GLD est.)": {"regime": "positive"},
    "Session volume": {"spike_stats": {"London": {"spikes": 8, "continuation_rate": 0.75}}},
    "Volatility (GVZ)": {"percentile": 0.5}}}


def test_rating_with_bias_and_regime():
    sig = {"side": "buy", "strategy": "VWAP reversal (NewYork)", "vwap_z": -2.2, "session": "NewYork"}
    assert rating.grade_signal(sig, CTX)["grade"] == "AA"


def test_rating_against_bias_is_filtered():
    sig = {"side": "sell", "strategy": "VWAP reversal", "vwap_z": 2.5}
    assert rating.grade_signal(sig, CTX)["grade"] == "NO TRADE"


def test_rating_regime_conflicts_downgrade():
    # continuation in positive gamma (−1) → AA becomes A
    sig = {"side": "buy", "strategy": "VWAP continuation (NewYork)", "rvol": 2.5, "session": "NewYork"}
    assert rating.grade_signal(sig, CTX)["grade"] == "A"
    # reversal in London where spikes continue 75% (−1) → A
    sig = {"side": "buy", "strategy": "VWAP reversal (London)", "vwap_z": -2.2, "session": "London"}
    assert rating.grade_signal(sig, CTX)["grade"] == "A"


def test_level_and_session_volume_adjust_grade():
    base = {"side": "buy", "strategy": "VWAP reversal (NewYork)", "vwap_z": -2.2, "session": "NewYork"}
    on_level = dict(base, v_session=3.0, level=3650, level_type="50", level_dist_atr=0.2)
    weak_vol = dict(base, v_session=1.6)
    assert rating.grade_signal(on_level, CTX)["grade"] == "AAA"   # AA +1 level
    assert rating.grade_signal(weak_vol, CTX)["grade"] == "A"     # AA −1 volume


def test_rsi_retest_uses_its_own_volume_threshold():
    sig = {"side": "buy", "strategy": "RSI retest (Asia)", "session": "Asia", "v_session": 1.5}
    r = rating.grade_signal(sig, CTX)
    assert not any("edge starts" in x for x in r["reasons"])
    assert r["setup"] == "continuation"
