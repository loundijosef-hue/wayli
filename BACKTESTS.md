# Backtest log

## 2026-11-28 — VWAP + volume setups, TradingView Strategy Tester
OANDA:XAUUSD, 15m, Jun 1 – Nov 27 2026 (the history TradingView Essential allows). $25K, 0.5% risk per trade, 2R target, slippage included, 80/20 split on 2026-10-24.

| Variant (full period) | Trades | Win % | Profit factor | Net | Max DD |
|---|---|---|---|---|---|
| No filters, BE at 1R | 91 | 25% | 0.94 | −1.06% | 7.09% |
| Macro + GVZ filters, BE at 1R | 66 | 26% | 1.13 | +1.57% | 3.77% |
| Filters, BE at 1.5R | 65 | 29% | 1.17 | +2.26% | 4.02% |
| **Filters, no BE** | 65 | 35% | **1.45** | **+5.94%** | **2.76%** |

80/20 for "filters, no BE": Train 53 trades, PF 1.22, +2.41%, DD 2.32%. Test 12 trades, PF 2.82, +3.45%, DD 1.32%.

**Findings**
- The macro filter (real yields + DXY) and the GVZ stress filter cut the drawdown from 7.1% to about 3% and turn the result from losing to winning.
- Moving SL to BE at 1R or 1.5R lowers results on this 2R setup, because winners get stopped at entry before reaching the target.
- Shorts (CONT S and REV S) made most of the profit. Gold fell from about 4,400 to 3,650 over this period, so this may be a regime effect.
- **Not proven yet.** The test window has only 12 trades (the rule needs 20 or more), and the sample covers 6 months of one trend. Next: a longer backtest in Python on 2 years of 60m data.

## 2026-11-28 (v2): session volume + bank/psych levels + higher R:R
Same data. Each trade logged its features (via Pine `log.info`): entry-bar volume vs the average bar of the current session (`v`), vs that session's 20-day norm (`b`), and the nearest $25/$50/$100 level with its distance in ATR. Raw trades are in `data/backtests/tv_v2_3R_trades.csv`.

**Winners vs losers (55 trades, 3R target, no volume filter)**
| Volume vs session so far | Trades | Win % | Avg R |
|---|---|---|---|
| < 2× | 20 | 15% | −0.18 |
| 2–3× | 16 | 31% | +0.43 |
| 3–4× | 11 | 45% | +0.73 |
| > 4× | 8 | 38% | +0.67 |

Setups within 0.5 ATR of a level averaged +0.48 to +0.63R, against +0.06 to +0.17R further away. The rule was chosen on the first 80% only: `v ≥ 2.5×` gave Train +0.58R per trade and Test +1.25R.

**TradingView, macro and GVZ filters on, no BE, volume ≥ 2.5× session**
| Target | Trades | Win % | Profit factor | Net | Max DD |
|---|---|---|---|---|---|
| 2R | 33 | 39% | 1.81 | +4.66% | 2.32% |
| 2.5R | 31 | 39% | 2.20 | +6.56% | 1.81% |
| **3R** | 30 | 43% | **3.39** | **+12.17%** | **1.37%** |
| 3R + level within 0.5 ATR required | 13 | 54% | 3.21 | +5.45% | 0.74% |

80/20 at 3R: Train 22 trades, PF 2.87, +7.37%. Test 9 trades, PF 6.6, +5.71%, 67% wins.

**Applied to the live system:** volume ≥ 2.5× the session average is required in the TradingView signal script. The target is 3R. A level within 0.5 ATR raises the grade one step. BE alerts are off by default in the script (`beR = 0`).
**Caveat:** this is still only 30 trades over 6 months of a falling market. Confirm on a longer history before trading full size.

## 2026-11-28 (v3): RSI cross → retest setup + smart break-even study
New setup from the user's "RSI Alerts" idea. RSI(14) crosses its 14-SMA, the cross bar's price becomes a zone, and the entry is the first retest of that zone within 20 bars. It needs a rejection candle, RSI still on the right side of its MA and of 50, and a stop beyond the zone. Also fixed: stop and target are now placed on the entry bar, a minimum stop of 0.3 ATR applies, and margin is set to 1:20, which removed a margin call.

**What the retest needs (112 RSI trades, no filter):** retest-bar volume ≥ 1.2× the session average gave +0.61R per trade; < 0.8× gave −0.26R. The Asia session was best (+0.38R).

**Break-even study (155 trades):** 34 of 97 losers reached +1R before losing. In 23 of those, opposite-direction volume or a volume dry-up appeared after +1R. The same warnings appeared in 26 of 44 winners, so they do not separate winners from losers.

| BE rule (VWAP + RSI retest with vol ≥ 1.2×) | Trades | Win % | PF | Net | Max DD |
|---|---|---|---|---|---|
| **Off** | 93 | 37% | **1.90** | **+22.95%** | 4.85% |
| At +1R | 108 | 26% | 1.67 | +15.54% | 5.49% |
| Counter-volume after +1R | 103 | 31% | 1.64 | +16.99% | 5.58% |
| Volume dry-up after +1R | 105 | 30% | 1.70 | +17.82% | 5.67% |
| Lock +1R at +2R | 108 | 38% | 1.64 | +18.49% | 4.73% |

80/20 (BE off): Train 72 trades, PF 1.46, +9.6%, DD 4.2%. Test 21 trades, PF 3.93, +11.8%, 57% wins. This is the first test window with 20 or more trades.
**Decision:** no break-even. Run the RSI retest with volume ≥ 1.2× alongside the VWAP setups (volume ≥ 2.5×), with a 3R target.
**Caveat:** the 4.85% drawdown is about half of a 10% max loss. On the 100K and 50K accounts, risk 0.25–0.35% per trade instead of 0.5%.

## 5-minute test (2026-11-28)

TradingView Essential only loads 5m history back to **Oct 5, 2026** (~8 weeks), so 5m can't be tested on the Jun–Nov window.

| Variant (5m, Oct 5 – Nov 27) | Trades | Win % | PF | Return | Max DD |
|---|---|---|---|---|---|
| Same settings as 15m | 81 | 23% | 0.91 | −2.2% | 16.3% |
| + time stop 72 bars / retest 60 bars (same clock time) | 75 | 27% | 0.96 | −1.1% | 16.3% |
| Volume 3.0× / RSI 1.5× | 56 | 30% | 1.30 | +5.5% | 10.1% |
| Volume 3.5× / RSI 2.0× | 36 | 28% | 1.17 | +2.0% | 8.9% |
| Target 2R | 86 | 34% | 0.93 | −1.8% | 14.0% |
| Target 4R | 77 | 25% | 1.18 | +4.7% | 15.8% |
| **Volume 3.0× / RSI 1.5× + SL buffer 0.75 ATR** | 46 | 37% | **1.78** | +10.6% | 5.5% |
| …SL buffer 0.6 / 1.0 (plateau check) | 49 / 44 | 35 / 36% | 1.57 / 1.72 | +8.9 / +9.5% | 4.3 / 5.4% |

Tuned 5m, train (Oct 5–Nov 16): 38 trades, PF 1.38, +4.7%. Test (Nov 16–27): 8 trades, PF 5.3 (too few to trust).

Same period as the 15m test window (Oct 24 – Nov 27):
- 15m v3 (unchanged): 21 trades, PF **3.93**, +11.8%, DD 2.25%
- 5m tuned: 30 trades, PF 2.12, +9.0%, DD 3.5%
- 5m with 15m settings: 50 trades, PF 1.33, +4.8%, DD 8.6%

**Verdict:** keep 15m live. 5m only works after tightening volume and widening the stop (i.e. making it act like 15m), the tuning used the same 8 weeks it's scored on, and on 5m the spread is a much bigger share of the stop. Revisit 5m once more history accumulates.

## Other brokers' feeds — same rules, nothing retuned (2026-11-28)

15m, Jun 1 – Nov 27 2026. "Test" = after the Oct 24 split (data the rules were never tuned on).

| Feed | Full: trades / PF / return / DD | Test: trades / PF / return |
|---|---|---|
| OANDA (tuned on) | 93 / 1.90 / +23.0% / 4.9% | 21 / 3.93 / +11.8% |
| Pepperstone | 45 / 1.96 / +12.0% / 3.6% | 11 / 2.26 / +3.7% |
| IC Markets | 65 / 1.92 / +17.6% / 3.6% | 13 / 4.64 / +8.5% |
| Capital.com | 72 / 2.13 / +22.1% / 4.1% | 18 / 4.27 / +11.2% |
| FXCM (FX:) | 83 / 1.87 / +20.0% / 5.4% | 16 / 5.56 / +11.3% |
| COMEX GC1! futures (real exchange volume) | 84 / 1.03 / +0.9% / 6.4% | 16 / 2.23 / +5.3% |
| FOREX.com, FXCM:, Saxo | no trades (feed has no volume) | — |

Verdict: not OANDA-specific — every CFD feed with tick volume is profitable with PF ≈ 1.9–2.1. On futures (real volume, different prices/rolls) it only breaks even over the full period, so the volume rule is calibrated to CFD tick volume — which is what FundingPips/MT5 uses.

## Quarter-by-quarter & walk-forward (2026-11-28) — the important one

### TradingView brokers, split by quarter (15m, same rules)
| Broker | Jun 2026 | Q3 2026 | Q4 2026 (to Nov 27) |
|---|---|---|---|
| OANDA | PF 1.58 (17) | PF 1.65 (40) | PF 2.34 (36) |
| Pepperstone | 1.15 (8) | 1.94 (23) | 2.54 (14) |
| IC Markets | 1.41 (12) | 1.81 (33) | 2.43 (20) |
| Capital.com | 1.33 (14) | 1.76 (34) | 3.36 (24) |
| FXCM (FX:) | 0.89 (14) | 1.51 (42) | 3.34 (27) |
TradingView Essential can't go before Jun 2026 on 15m (custom ranges = Premium).

### Dukascopy 2024-Q1 → 2026-Q4 (Python port in research/, matches TV: PF 1.92 on Jun–Nov 2026)
Live v3 rules, no cost: 424 trades, PF 1.11, +37R over 3 years. With $0.30 round-trip cost: PF 1.04.
Per quarter (PF, no cost): 24Q1 1.29 · 24Q2 0.75 · 24Q3 1.45 · 24Q4 1.04 · 25Q1 0.95 · 25Q2 0.74 · 25Q3 0.99 · 25Q4 0.84 · 26Q1 0.93 · 26Q2 1.24 · **26Q3 1.59 · 26Q4 2.67**.
→ The edge is concentrated in the period the rules were tuned on. On the 9 unseen quarters it is ≈ break-even.

Unseen data (2024 → May 2026) breakdown: RSI retest −0.07R/trade (234 trades), VWAP continuation +0.25R, VWAP reversal +0.12R; shorts −25R, longs +30R (gold bull market).

Adaptive volume thresholds (session percentile over trailing 60 days, calibrated on Jun–Nov 2026 only): PF 1.09 vs 1.11 fixed — no improvement. Session volume levels do drift a lot by quarter (London bars ≥2.5× session: 0.1%–2.8% of bars), but adapting the threshold doesn't create an edge.

Walk-forward ($0.30 cost), PF train 24Q1–25Q2 / test 25Q3–26May / tuned Jun–Nov 26:
live v3 0.96 / 0.91 / 1.96 · trend100 1.15 / 1.16 / 1.17 · trend50 1.05 / 1.23 / 1.34 · VWAP-only+trend50 1.28 / 1.08 / 2.10 · RSI-only 0.91 / 1.23 / 1.89 · no macro 1.11 / 0.93 / 1.42.
Nothing is robustly strong; a daily-trend filter (prev close vs 100-day SMA) is the only thing positive in all three windows, but PF ~1.15 is thin.

**Verdict:** v3's Jun–Nov 2026 results are mostly regime + fitting, not a durable edge.

## Seasonal calibration: quarter Q of year Y uses the best settings from quarter Q of year Y-1 (2026-11-28)
Dukascopy 15m, $0.30 cost, macro + GVZ filters always on. Menu of 360 settings: OB/OS filter (off / guard 1h RSI 70-30 / extreme 15m RSI<30 or >70 in last 2h / pullback 1h RSI vs 50) × higher-TF trend (off / daily 50 / daily 100 / 4h EMA50 / 4h+daily100) × setups (all / VWAP / RSI) × volume (2.0/1.0, 2.5/1.2, 3.0/1.5) × target (2R/3R).

| Quarter | v3 (live) | Seasonal pick | Picked on |
|---|---|---|---|
| 2025Q1 | −4.4R | +8.9R (13) | 2024Q1 |
| 2025Q2 | −3.5R | −3.2R (6) | 2024Q2 |
| 2025Q3 | −1.9R | −1.1R (25) | 2024Q3 |
| 2025Q4 | −5.9R | +8.7R (11) | 2024Q4 |
| 2026Q1 | −1.3R | −2.1R (6) | 2025Q1 |
| 2026Q2 | +5.5R | +12.7R (23) | 2025Q2 |
| 2026Q3 | +8.9R* | +9.5R (15) | 2025Q3 |
| 2026Q4 | +16.7R* | +9.9R (6) | 2025Q4 |
*v3 was tuned on Jun–Nov 2026.

Totals: seasonal 2025 +13.3R / 2026 +30.0R (+43R on 105 trades, ≈ +0.4R/trade after costs) — better than 98% of random setting picks. Trailing-12-month calibration failed (−12R / −5R).
Average effect across all 360 settings (total R 2024–26): HTF filter off +4.8 vs daily-100 +17.5 / daily-50 +16.1 / 4h+d100 +15.8; OB/OS off +22.6, guard +18.0, extreme +7.7, pullback +2.6 (OB/OS as an entry trigger hurts; as a guard it's neutral); 3R +15.3 vs 2R +10.1.
Few settings repeat across years in Q1/Q2 (2 of 360 positive in both 2025 and 2026) vs Q3 (36) and Q4 (74).
Tables: config/quarter_params_2026.yaml (used for 2026 test), config/quarter_params_2027.yaml (Q4 provisional — rerun in January).

## v4 in TradingView (seasonal settings, Jun 1 – Nov 27 2026 — settings were chosen on 2025, so this is out of sample)
| Broker | Trades | Win % | PF | Return | Max DD |
|---|---|---|---|---|---|
| OANDA | 54 | 35% | 1.78 | +12.0% | 4.1% |
| Pepperstone | 31 | 42% | 2.20 | +10.0% | 4.4% |
| IC Markets | 43 | 40% | 1.80 | +9.8% | 3.3% |
| Capital.com | 41 | 41% | 2.21 | +13.2% | 3.3% |
| FXCM (FX:) | 52 | 37% | 1.75 | +11.3% | 3.6% |
(v3's +23% on OANDA over the same months was in-sample.)

## Session volume profile (v4.1) — 2026-11-28
Profiles per session (Asia/London/NY) from 1-minute data: POC, 70% value area, naked POCs. Tested on top of v4 (each quarter's seasonal settings). Variant chosen on 2025, judged blind on 2026 (Dukascopy, $0.30 cost, R):

| Variant | 2025 trades / PF / R | 2026 trades / PF / R |
|---|---|---|
| v4 (no profile) | 55 / 1.37 / +13.4 | 50 / 1.92 / +30.0 |
| **+ value-area rejection (vol ≥1.5×) + TP at profile level (2–5R)** — picked on 2025 | 103 / 1.25 / +18.0 | 114 / 1.43 / +32.9 |
| + value-area rejection only | 104 / 1.20 / +14.1 | 106 / 1.59 / +40.9 |
| + all value-area setups (rejection + acceptance) | 159 / 0.96 / −5.1 | 144 / 1.58 / +54.4 |
| require a profile level ≤0.5 ATR | 30 / 1.27 / +5.4 | 41 / 1.09 / +2.6 |
| TP at profile level only | 54 / 1.30 / +10.6 | 56 / 1.81 / +29.8 |
Value-area acceptance (breakout) lost −0.27R/trade in 2025 → dropped. Profile levels as a filter cut good trades → dropped. Note: the rejection-only variants were added after seeing the setup breakdown.
Max DD (R): v4 8.8 / 11.3, v4.1 8.6 / 9.9. Worst losing streak: v4 7 / 6, v4.1 9 / 9.

TradingView, Jun 1 – Nov 27 2026 (v4 → v4.1): OANDA +12.0% → +17.4% (PF 1.78 → 1.95, 54 → 65 trades) · Pepperstone +10.0 → +9.0% · IC Markets +9.8 → +8.8% · Capital.com +13.2 → +12.0% · FXCM +11.3 → +14.1%. Same max DD.
Verdict: about twice as many trades for roughly the same total edge (lower PF per trade). Marginal improvement, not a breakthrough.

## Losing streaks — causes and fixes (2026-11-28)
Streak losses (runs ≥5) vs other trades: ATR >1.2× its 20-day median (win 23–24%, ≈0R/trade), more often against the 4h trend (62% vs 74% with it for winners), New York session over-represented (50% vs ~30%), clustered at market turns (Sep 2025, Apr–May 2026). Volume, setup type and macro alignment do not explain them.

Dukascopy, 2025 / 2026 (R, PF, max DD in R, worst run of full losses):
| Variant | Trades | Win % | PF | R | Max DD | Worst |
|---|---|---|---|---|---|---|
| v4.1 | 103 / 114 | 30 / 33 | 1.25 / 1.43 | +18.0 / +32.9 | 8.6 / 9.9 | 6 / 9 |
| A: skip high vol (ATR>1.2×) | 77 / 97 | 35 / 36 | 1.46 / 1.59 | +24.2 / +37.8 | 6.9 / 9.4 | 6 / 9 |
| B: skip high vol + no Friday | 56 / 73 | 36 / 42 | 1.56 / 2.09 | +21.3 / +46.8 | 6.5 / 9.3 | 6 / 9 |
| BE at 1R only when high vol/Friday | 117 / 119 | 25 / 32 (+19 / 13% BE) | 1.26 / 1.67 | +17.0 / +44.0 | 7.4 / 10.0 | 4 / 9 |
| BE at 1R when any risk flag (vol/against 4h/NY/Fri) | 122 / 131 | 22 / 24 | 1.23 / 1.44 | +14.8 / +27.9 | 7.4 / 10.0 | 4 / 7 |
| BE at 1R on every trade | 124 / 138 | 20 / 20 | 1.21 / 1.31 | +12.7 / +17.9 | 7.7 / 8.5 | 4 / 7 |
Always-follow-4h: +24.6 / +24.5. Targeted BE ≈ v4.1 in 2025, better in 2026; skipping risky trades (B) is better in both years. BE on every trade still hurts.

## v4.2 = v4.1 + break-even at +1R on risky trades (ATR >1.2× 20-day median, or Friday) — live 2026-11-28
Dukascopy: 2025 117 trades, +17.0R (v4.1 +18.0) · 2026 119 trades, +44.0R (v4.1 +32.9). 48% of trades are flagged risky.
Typical sizes (1 pip = $0.10): SL median 111 pips (25–75%: 73–175), TP median 342 pips (203–529); R:R 1:3 on 58% of trades, 1:2–1:5 at a volume-profile level otherwise.
TradingView Jun–Nov 2026 (v4.1 → v4.2): OANDA +17.4 → +18.7% (DD 4.1 → 3.6%) · Pepperstone +9.0 → +8.5% (DD 4.4 → 4.0%) · IC +8.8 → +7.0% (DD 4.6 → 4.2%) · Capital.com +12.0 → +11.9% · FXCM +14.1 → +17.2% (DD 3.6 → 3.2%).

## Day trading: tight SL (same 2–3R) and no-Asia filter (2026-11-28)
Dukascopy 15m, v4.2 entries + seasonal settings, max hold 2h, stall exit 1h, risky-BE at 1R, $0.30 cost.
Script: `python -m research.vp_test` → data/daytrade3_trades.csv. Asia = 21:00–07:00 UTC.

| Variant | 2025 R (n, PF) | 2026 R (n, PF) | median SL pips 25/26 |
|---|---|---|---|
| v4.2 swing (live) | +17.0 (117, 1.26) | +44.0 (119, 1.67) | 82 / 151 |
| v4.2 swing, no Asia | +13.3 (66, 1.37) | +5.2 (50, 1.17) | 88 / 174 |
| Day 2h, normal SL, TP 2R | +9.9 (135, 1.18) | +20.4 (160, 1.34) | 78 / 146 |
| Day 2h, normal SL, TP 3R | +15.8 (133, 1.29) | +14.7 (157, 1.25) | 78 / 146 |
| Day 2h, normal SL, no Asia, 2R/3R | +7.5 / +8.3 | 0.0 / −2.5 | 89 / 174 |
| SL ≤ 30 pips, TP 3R, no Asia | +23.1 (72, 1.57) | **−26.8** (55, 0.45) | 30 / 30 |
| SL ≤ 50 pips, TP 3R | +19.7 | **−8.7** | 50 / 50 |
| SL ≤ 0.5 ATR, TP 3R, no Asia | +20.6 | **−21.8** | 23 / 46 |
| SL ≤ 0.75 ATR, TP 3R, no Asia | +16.5 | −6.0 | 35 / 68 |
| SL ≤ 0.5–1 ATR, with Asia | −8 … +12 | −27 … +12 | |

Conclusion: tight stops look good in 2025 (calm gold) but break blind in 2026 (volatility ~2x) — stops sit inside
normal noise. Fixed-pip stops are the worst. Removing Asia removes most of the 2026 profit (Asia = 105/157 trades, +16.6R
of +20.7R in the day-trading version). Best day-trading option stays: normal structural SL, 2h cap, TP 2R.

## ICT Power of 3 (Asia accumulation → kill-zone sweep → MSS + FVG) (2026-11-28)
`python -m research.ict` → data/ict_grid.csv. Dukascopy 1m execution (SL first on ambiguous minutes), $0.30 cost,
max hold 2h, no Asia trading. Asia range 19:00–00:00 NY; kill zones London 02–05 NY, NY 07–10 NY.
- Textbook (both KZ, FVG-midpoint limit, 2R, no filters): 2024 −14.1R (135 tr) · 2025 −8.3R · 2026 −10.9R. Median SL 60 pips, hold 53 min.
- Grid 720 combos (zones × entry near/CE/market × 2R/3R × displacement × daily trend × Asia-range size × NY liquidity × BE):
  only 2 positive in all 3 years; top-10 chosen on 2024+2025 average −0.7R in blind 2026; all-combo average 2026 −3.3R.
- Only survivors: London KZ, market entry on displacement MSS, with daily 50-SMA trend, 2R: +0.1 / +7.5 / +3.5R (36/32/21 trades) —
  too few trades and 2 of 720 = consistent with luck.
- Daily-trend filter helps every family (off −16/−12/−6 → d50 −6/+1/−2) but not enough.
Also: v4.2's profitable "Asia" trades are 23:00–02:00 UTC (2026: +37R of +44R), i.e. around the Tokyo open.

## v4.3 — London/New York only + Asian range (live 2026-11-28)
Asian session (21:00–07:00 UTC) = no entries; its high/low drawn and used for a new "Asian-range sweep" setup
(sweep of the Asian high/low, rejected, volume ≥ 1.0× session) — always grade BBB (half size, 25K/10K only).
Dukascopy, seasonal picks, swing exits as v4.2:
| | 2024* | 2025 | 2026 |
|---|---|---|---|
| London/NY only, $0.50 cost | +4.6R (110) | +11.2R (66) | +4.6R (50) |
| + Asian sweep (v4.3), $0.50 | −10.3R (154) | +12.2R (113) | +16.3R (99) |
| Asian sweep trades alone | −11.7R (49) | +5.6R (50) | +12.4R (56) |
*2024 uses the fixed a-priori settings (no seasonal table for 2024).
Asian levels as TP targets: no gain (not used).
Monte Carlo (212 trades, 100-trade paths): median max DD 12.6R, p95 24.9R; median worst losing streak 11, p95 19;
PF of 40 trades p5 0.60 → STOP rule = 25R signal drawdown or PF(40) < 0.60.
TradingView OANDA Jun 1–Nov 27 2026 (MC Backtest v4.3, $0.50 round trip): +12.85%, PF 1.79, 61 trades, win 33%, DD 2.93%.
