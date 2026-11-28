"""Prop-firm-aware position sizing, per account.

risk $ = size × risk_pct × grade_mult × mode_mult × peak_brake, then capped by
the room left before the max-loss and daily-loss limits.
"""
from dataclasses import dataclass, field
import math

GRADES = ["BBB", "A", "AA", "AAA"]  # ascending quality


@dataclass
class AccountStatus:
    id: str
    size: float
    balance: float
    max_loss_floor: float      # balance that breaches max loss
    buffer: float              # $ left before max-loss breach
    daily_room: float          # $ left before daily-loss breach
    health: float              # buffer / full max-loss allowance (0..1)
    mode: str                  # normal | caution | recovery
    from_peak_pct: float = 0.0 # % below the peak balance
    braked: bool = False       # 3%-from-peak brake active


@dataclass
class Allocation:
    account_id: str
    mode: str
    take: bool
    lots: float
    risk_usd: float
    risk_pct_of_size: float
    reason: str
    notes: list = field(default_factory=list)


def account_status(acc: dict, policy: dict) -> AccountStatus:
    size, balance = acc["size"], acc["balance"]
    allowance = size * acc["max_loss_pct"] / 100
    floor = size - allowance
    buffer = max(0.0, balance - floor)

    day_ref = acc.get("day_start", balance)
    daily_room = max(0.0, balance - (day_ref - day_ref * acc["daily_loss_pct"] / 100))

    health = buffer / allowance if allowance else 0.0
    mode = "recovery"
    for name, m in sorted(policy["modes"].items(), key=lambda kv: -kv[1]["min_health"]):
        if health >= m["min_health"]:
            mode = name
            break

    peak = max(acc.get("peak", size), balance)
    from_peak = (peak - balance) / peak * 100
    braked = from_peak >= policy.get("peak_brake_pct", 3.0)
    return AccountStatus(acc["id"], size, balance, floor, buffer, daily_room, health, mode,
                         from_peak, braked)


def lots_for_risk(risk_usd: float, stop_usd: float, policy: dict) -> float:
    """Lots = risk $ / (stop distance $ × oz per lot), rounded DOWN to lot step."""
    if stop_usd <= 0:
        raise ValueError("stop distance must be > 0")
    raw = risk_usd / (stop_usd * policy["oz_per_lot"])
    step = policy["lot_step"]
    return round(math.floor(raw / step + 1e-9) * step, 2)


def allocate(acc: dict, grade: str, stop_usd: float, policy: dict) -> Allocation:
    st = account_status(acc, policy)
    min_grade = acc.get("min_grade", "BBB")
    if grade not in GRADES or GRADES.index(grade) < GRADES.index(min_grade):
        return Allocation(st.id, st.mode, False, 0, 0, 0,
                          f"{acc.get('role', 'this')} account takes grade ≥ {min_grade} only")

    notes = []
    pct = acc.get("risk_pct", 0.5) * policy["grade_mult"].get(grade, 1.0)
    if policy["grade_mult"].get(grade, 1.0) < 1:
        notes.append(f"grade {grade} → half size")
    pct *= policy["modes"][st.mode]["risk_mult"]
    if policy["modes"][st.mode]["risk_mult"] < 1:
        notes.append(f"{st.mode} mode (little room left)")
    if st.braked:
        pct *= policy.get("peak_brake_mult", 0.5)
        notes.append(f"{st.from_peak_pct:.1f}% below peak → half risk")

    base = st.size * pct / 100
    cap_buffer = st.buffer * policy["max_share_of_buffer"]
    cap_daily = st.daily_room * policy["max_share_of_daily"]
    risk_usd = min(base, cap_buffer, cap_daily)
    if risk_usd < base - 0.01:
        notes.append("capped by " + ("max-loss room" if risk_usd == cap_buffer else "today's daily-loss room"))

    lots = lots_for_risk(risk_usd, stop_usd, policy)
    if lots < policy["min_lot"]:
        return Allocation(st.id, st.mode, False, 0, 0, 0,
                          f"stop too wide: 0.01 lot would risk more than ${risk_usd:,.0f}")

    real_risk = lots * stop_usd * policy["oz_per_lot"]
    return Allocation(st.id, st.mode, True, lots, real_risk, real_risk / st.size * 100,
                      "ok", notes)


def allocate_all(accounts: list[dict], grade: str, stop_usd: float, policy: dict) -> list[Allocation]:
    return [allocate(a, grade, stop_usd, policy) for a in accounts]
