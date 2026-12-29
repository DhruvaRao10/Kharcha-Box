import base64
import logging
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import brain, sarvam
from .config import LANGUAGES, PRESETS, SARVAM_API_KEY
from .money import IST, NO_JOKES, spending_summary
from .schemas import PaymentIn

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app):
    async with httpx.AsyncClient() as client:
        app.state.client = client
        yield


app = FastAPI(lifespan=lifespan)


@app.exception_handler(sarvam.SarvamError)
async def sarvam_failed(request, e):
    log.error("%s", e)
    if e.status == 402:
        return JSONResponse({"error": "The box is out of credits"}, 503)
    return JSONResponse({"error": "The box is not working right now"}, 502)


def ms_since(start):
    return round((time.perf_counter() - start) * 1000)


async def say(client, line, lang):
    try:
        audio = await sarvam.speak(client, line, lang)
        return base64.b64encode(audio).decode(), []
    except sarvam.SarvamError as e:
        if e.fatal:
            raise
        return None, ["bulbul"]  # browser voice takes over


@app.get("/api/health")
async def health():
    return {"ok": True, "key_present": bool(SARVAM_API_KEY)}


@app.get("/api/config")
async def config():
    return {
        "languages": {code: lang["name"] for code, lang in LANGUAGES.items()},
        "roast_levels": ["Mild", "Medium", "Savage"],
        "presets": PRESETS,
    }


@app.post("/api/payment")
async def payment(body: PaymentIn, request: Request):
    client = request.app.state.client
    start = time.perf_counter()
    lang = body.lang_fixed or body.lang
    now = datetime.now(IST)

    category, degraded = await brain.find_category(client, body.merchant)
    txn = {
        "id": uuid.uuid4().hex, "ts": now.isoformat(), "merchant": body.merchant, "category": category,
        "amount_inr": body.amount_inr, "outcome": "none", "leds": None, "excuse_type": None,
    }
    summary = spending_summary([t.model_dump() for t in body.ledger] + [txn], body.budget, now)
    gentle = category in NO_JOKES

    writing = time.perf_counter()
    line, english, failed = await brain.write_roast(client, txn, summary, lang, body.roast_level, gentle)
    write_ms = ms_since(writing)
    degraded += failed

    speaking = time.perf_counter()
    audio, failed = await say(client, line, lang)
    degraded += failed

    return {
        "txn": txn, "summary": summary, "tone": "gentle" if gentle else "roast", "lang": lang,
        "line": line, "english": english, "audio_b64": audio, "audio_mime": "audio/mpeg",
        "degraded": degraded,
        "timings_ms": {"write": write_ms, "speak": ms_since(speaking), "total": ms_since(start)},
    }


app.mount("/", StaticFiles(directory=Path(__file__).resolve().parent.parent / "static", html=True))
