"""Webhook receiver: TradingView alert → processing → Telegram.

Run:  uvicorn mc.server:app --port 8000
TradingView alert webhook URL:  https://<your-host>/tv
"""
import hmac
from fastapi import FastAPI, HTTPException, Request
from . import telegram
from .config import WEBHOOK_SECRET
from .signals import process_signal, process_event

app = FastAPI(title="Monte Christo")


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/tv")
async def tradingview(req: Request):
    try:
        data = await req.json()
    except Exception:
        raise HTTPException(400, "body must be JSON")
    if not hmac.compare_digest(str(data.get("secret", "")), WEBHOOK_SECRET):
        raise HTTPException(403, "bad secret")

    if data.get("type", "signal") == "signal":
        text, sid = process_signal(data)
        telegram.send(text)
        return {"ok": True, "signal_id": sid}

    text = process_event(data)
    telegram.send(text)
    return {"ok": True}
