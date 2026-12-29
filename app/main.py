import base64
import logging
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

import httpx
from fastapi import FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from . import brain, prompts, sarvam
from .config import LANGUAGES, PRESETS, SARVAM_API_KEY
from .money import IST, NO_JOKES, spending_summary
from .schemas import ExcuseContext, PaymentIn

log = logging.getLogger(__name__)
MAX_AUDIO = 2 * 1024 * 1024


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
    if e.product == "saaras" and not e.fatal:
        return JSONResponse({"error": "The box could not hear that, type it instead"}, 502)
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



@app.post("/api/excuse")
async def excuse(
    request: Request,
    context: str = Form(),
    audio: UploadFile | None = None,
    text: str = Form(default="", max_length=500),
):
    try:
        ctx = ExcuseContext.model_validate_json(context)
    except ValidationError as e:
        raise RequestValidationError(e.errors()) from e
    text = text.strip()
    if not audio and not text:
        raise HTTPException(422, "send audio or text")

    client = request.app.state.client
    start = time.perf_counter()
    if audio:
        clip = await audio.read(MAX_AUDIO + 1)
        if len(clip) > MAX_AUDIO:
            raise HTTPException(413, "recording is too big")
        heard = await brain.hear(client, clip, audio.content_type or "audio/webm", ctx.lang_fixed)
    else:
        heard = {"own": text, "english": text, "detected": brain.typed_language(text), "probability": None}
    hear_ms = ms_since(start)
    lang = brain.pick_language(ctx.lang_fixed, heard["detected"], heard["probability"], ctx.lang)

    if not heard["english"]:
        line = prompts.NOT_HEARD[lang]
        voice, degraded = await say(client, line, lang)
        return {
            "status": "not_heard", "lang": lang, "line": line, "english": prompts.NOT_HEARD["en-IN"],
            "audio_b64": voice, "audio_mime": "audio/mpeg", "degraded": degraded,
        }

    txn = ctx.txn.model_dump()
    ledger = [t.model_dump() for t in ctx.ledger if t.id != ctx.txn.id] + [txn]
    summary = spending_summary(ledger, ctx.budget, datetime.now(IST))

    step = time.perf_counter()
    judged, degraded = await brain.judge_excuse(client, "A", txn, summary, heard["english"], True)
    judge_ms = ms_since(step)

    step = time.perf_counter()
    line, english, failed = await brain.write_verdict(
        client, txn, judged, heard["english"], ctx.roast_line, lang, ctx.roast_level
    )
    write_ms = ms_since(step)
    degraded += failed

    step = time.perf_counter()
    voice, failed = await say(client, line, lang)
    degraded += failed

    return {
        "status": "ok", "lang": lang, "heard": heard["own"], "heard_english": heard["english"],
        **{k: judged[k] for k in ("leds", "score", "excuse_type", "verdict")},
        "line": line, "english": english, "audio_b64": voice, "audio_mime": "audio/mpeg",
        "degraded": degraded,
        "timings_ms": {
            "hear": hear_ms, "judge": judge_ms, "write": write_ms, "speak": ms_since(step),
            "total": ms_since(start),
        },
    }


app.mount("/", StaticFiles(directory=Path(__file__).resolve().parent.parent / "static", html=True))
