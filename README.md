# Monte Christo — Gold signal & prop-account risk system

```
TradingView (Pine: VWAP + volume setups) ──webhook──▶ server (sizing, news guard, GVZ)
                                                         ├──▶ Telegram alerts
                                                         └──▶ journal.db ──▶ dashboard
```
You place every trade **manually** in MT5. The system tells you which account, how many lots, where to put the SL, and when to move it to break-even.

## 1. Install (once)
```bash
cd "Monte Christo"
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env
```

## How a signal is graded
`mc/context.py` computes the modules, and `mc/rating.py` turns them into a grade (NO TRADE / BBB / A / AA / AAA):
- **Direction:** real yields (w3), DXY (w2), macro news (w2), COT (w1), lead-lag (w1), seasonality (w0.5). Together these give the composite bias.
- **Regime:** dealer gamma (positive → reversals, negative → continuation), plus session volume-spike history.
- **Setup:** how far price is from VWAP (in σ) and relative volume.
- **Stress:** GVZ percentile (the rule-of-16 expected move) and the GLD options bid-ask spread.
- **Track record:** a strategy that fails its 80/20 test is downgraded one grade.

## 2. Telegram bot
1. In Telegram, message **@BotFather**, send `/newbot`, and copy the token into `.env`.
2. Send any message to your new bot, then open
   `https://api.telegram.org/bot<TOKEN>/getUpdates` and copy `chat.id` into `.env`.

## 3. Your accounts
Edit `config/accounts.yaml`, or use the **Accounts** tab in the dashboard. Update the balance and start-of-day value each day.
Check `max_loss_pct`, `daily_loss_pct` and `stage` against your FundingPips dashboard.

## 4. Run
```bash
.venv/bin/uvicorn mc.server:app --port 8000     # webhook receiver
.venv/bin/streamlit run dashboard.py            # dashboard → http://localhost:8501
.venv/bin/python -m mc.scheduler                # market report, news scoring & warnings, briefings
```
TradingView must reach the server over the internet. For testing, use a tunnel (`cloudflared tunnel --url http://localhost:8000`). For 24/7 use, a small VPS works.

## 5. TradingView
1. Open the Pine Editor, paste `tradingview/monte_christo_signals.pine`, and add it to a XAUUSD 5m or 15m chart.
2. In the script settings, set **Webhook secret** to the same value as `WEBHOOK_SECRET`.
3. Create an alert with condition **Monte Christo → Any alert() function call** and Webhook URL `https://<your-host>/tv`.
   (Webhooks need 2-factor authentication enabled on your TradingView account.)

## Tests
```bash
.venv/bin/python -m pytest -q
```

## Running 24/7 for free (GitHub Actions + TradingView)
- **Signals:** the TradingView script `tradingview/monte_christo_signals.pine` sends each signal straight to Telegram. Create one alert with condition "Any alert() function call" and webhook URL `https://api.telegram.org/bot<TOKEN>/sendMessage`, and set your chat id in the script inputs.
- **Everything else** runs in `.github/workflows/wayli.yml` every 10 minutes: Telegram commands, briefings, news warnings and scoring, and risk-change notices. It needs two repository secrets: `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`.
- **Telegram commands:** `/balance 25K 25150`, `/accounts`, `/report`, `/help`.
