"""80/20 out-of-sample test + Monte Carlo against prop-firm limits.

Workflow:
  1. Take a strategy's historical trades in R multiples (+2 = won 2R, -1 = lost 1R).
  2. Split chronologically: first 80% = build/tune, last 20% = untouched test.
  3. Strategy passes only if the 20% still holds up (expectancy > 0, similar win rate).
  4. Monte Carlo reshuffles the trades thousands of times to estimate
     the chance of hitting the daily or max loss at a given risk per trade.
"""
import numpy as np


def split_80_20(trades_r: list[float], train_frac: float = 0.8):
    n = int(len(trades_r) * train_frac)
    return trades_r[:n], trades_r[n:]


def stats(trades_r) -> dict:
    t = np.asarray(trades_r, dtype=float)
    if t.size == 0:
        return {"n": 0}
    wins = t[t > 0]
    losses = t[t <= 0]
    gross_loss = -losses.sum()
    return {
        "n": int(t.size),
        "win_rate": float(wins.size / t.size),
        "expectancy_r": float(t.mean()),
        "profit_factor": float(wins.sum() / gross_loss) if gross_loss else float("inf"),
        "avg_win_r": float(wins.mean()) if wins.size else 0.0,
        "avg_loss_r": float(losses.mean()) if losses.size else 0.0,
    }


def out_of_sample_report(trades_r: list[float]) -> dict:
    train, test = split_80_20(trades_r)
    s_tr, s_te = stats(train), stats(test)
    passed = (s_te.get("n", 0) >= 20 and s_te["expectancy_r"] > 0
              and abs(s_te["win_rate"] - s_tr["win_rate"]) < 0.15)
    return {"train_80": s_tr, "test_20": s_te, "passed": passed}


def monte_carlo(trades_r, risk_pct: float, max_loss_pct: float = 10, start_dd_pct: float = 0,
                target_pct: float | None = None, n_trades: int = 100, runs: int = 10_000,
                seed: int = 7) -> dict:
    """Bootstrap trade sequences. risk_pct = % of account size risked per trade (fixed).

    start_dd_pct: current drawdown (e.g. 6 for your 100K account).
    Returns probability of breaching max loss, and of hitting the target first.
    """
    rng = np.random.default_rng(seed)
    t = np.asarray(trades_r, dtype=float)
    samples = rng.choice(t, size=(runs, n_trades), replace=True) * risk_pct
    equity = -start_dd_pct + np.cumsum(samples, axis=1)     # % P&L vs starting size
    breach = (equity <= -max_loss_pct).any(axis=1)
    out = {"p_breach": float(breach.mean()),
           "median_final_pct": float(np.median(equity[:, -1])),
           "p5_final_pct": float(np.percentile(equity[:, -1], 5)),
           "worst_dd_p95_pct": float(np.percentile(equity.min(axis=1), 5))}
    if target_pct is not None:
        hit = equity >= target_pct
        first_hit = np.where(hit.any(axis=1), hit.argmax(axis=1), n_trades + 1)
        first_breach = np.where(breach, (equity <= -max_loss_pct).argmax(axis=1), n_trades + 1)
        out["p_target_before_breach"] = float((first_hit < first_breach).mean())
    return out
