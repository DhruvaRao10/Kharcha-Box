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
from .config import LANGUAGES, PRESETS
from .money import IST, NO_JOKES, budget_check, categorise, spending_summary
from .offers import OFFERS, best_offer
from .ratelimit import Limiter, client_ip
from .schemas import AskContext, ExcuseContext, OfferIn, PaymentIn

log = logging.getLogger(__name__)
MAX_AUDIO = 2 * 1024 * 1024
MAX_BODY = 3 * 1024 * 1024  # audio + ledger
MAX_AMOUNT = 1_000_000

transport = None  # cloudflare puts its own here


@asynccontextmanager
async def lifespan(app):
    async with httpx.AsyncClient(transport=transport) as client:
        app.state.client = client
        yield


app = FastAPI(lifespan=lifespan)
limiter = Limiter()


@app.middleware("http")
async def guard(request, call_next):
    if request.method == "POST":
        size = request.headers.get("content-length", "")
        if not size.isdigit() or int(size) > MAX_BODY:
            return JSONResponse({"error": "That is too big for the box"}, 413)
        ip = client_ip(request)
        env = request.scope.get("env")  # only there on cloudflare
        problem = await env.LIMITS.getByName("all").check(ip) if env else limiter.check(ip)
        if problem:
            return JSONResponse({"error": problem}, 429)
    response = await call_next(request)
    if not request.url.path.startswith("/api"):
        response.headers["Cache-Control"] = "no-cache"  # or people keep the old js after a deploy
    return response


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
    return {"ok": True, "key_present": bool(sarvam.SARVAM_API_KEY)}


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



def parse_context(model, context):
    try:
        return model.model_validate_json(context)
    except ValidationError as e:
        raise RequestValidationError(e.errors()) from e


async def listen(client, ctx, audio, text):
    text = text.strip()
    if audio:
        clip = await audio.read(MAX_AUDIO + 1)
        if len(clip) > MAX_AUDIO:
            raise HTTPException(413, "recording is too big")
        heard = await brain.hear(client, clip, audio.content_type or "audio/webm", ctx.lang_fixed)
    elif text:
        heard = {"own": text, "english": text, "detected": brain.typed_language(text), "probability": None}
    else:
        raise HTTPException(422, "send audio or text")
    lang = brain.pick_language(ctx.lang_fixed, heard["detected"], heard["probability"], ctx.lang)
    return heard, lang


async def ask_again(client, status, lines, lang, degraded=(), **more):
    voice, failed = await say(client, lines[lang], lang)
    return {
        "status": status, "lang": lang, "line": lines[lang], "english": lines["en-IN"],
        "audio_b64": voice, "audio_mime": "audio/mpeg", "degraded": [*degraded, *failed], **more,
    }


async def give_verdict(client, flow, ctx, heard, lang, txn, summary, english, context, fits, start):
    heard_at = time.perf_counter()
    judged, degraded = await brain.judge_excuse(client, flow, txn, summary, english, fits)
    judged_at = time.perf_counter()
    line, meaning, failed = await brain.write_verdict(
        client, flow, txn, judged, english, context, lang, ctx.roast_level
    )
    degraded += failed
    written_at = time.perf_counter()
    voice, failed = await say(client, line, lang)
    degraded += failed
    return {
        "status": "ok", "lang": lang, "heard": heard["own"], "heard_english": heard["english"],
        **{k: judged[k] for k in ("leds", "score", "excuse_type", "verdict", "gentle", "category")},
        "line": line, "english": meaning, "audio_b64": voice, "audio_mime": "audio/mpeg",
        "degraded": degraded,
        "timings_ms": {
            "hear": round((heard_at - start) * 1000), "judge": round((judged_at - heard_at) * 1000),
            "write": round((written_at - judged_at) * 1000), "speak": ms_since(written_at),
            "total": ms_since(start),
        },
    }


@app.post("/api/excuse")
async def excuse(
    request: Request,
    context: str = Form(),
    audio: UploadFile | None = None,
    text: str = Form(default="", max_length=500),
):
    ctx = parse_context(ExcuseContext, context)
    client = request.app.state.client
    start = time.perf_counter()
    heard, lang = await listen(client, ctx, audio, text)
    if not heard["english"]:
        return await ask_again(client, "not_heard", prompts.NOT_HEARD, lang)

    txn = ctx.txn.model_dump()
    ledger = [t.model_dump() for t in ctx.ledger if t.id != ctx.txn.id] + [txn]
    summary = spending_summary(ledger, ctx.budget, datetime.now(IST))
    said = brain.untag(ctx.roast_line) or "nothing"
    return await give_verdict(
        client, "A", ctx, heard, lang, txn, summary, heard["english"],
        f"You already said this to them, do not repeat its joke: {said}", True, start,
    )


@app.post("/api/ask-first")
async def ask_first(
    request: Request,
    context: str = Form(),
    audio: UploadFile | None = None,
    text: str = Form(default="", max_length=500),
):
    ctx = parse_context(AskContext, context)
    client = request.app.state.client
    start = time.perf_counter()
    heard, lang = await listen(client, ctx, audio, text)
    pending = ctx.pending.model_dump() if ctx.pending else None
    if not heard["english"]:
        return await ask_again(client, "not_heard", prompts.NOT_HEARD, lang, pending=pending)

    item, amount, serious = await brain.extract_purchase(client, heard["english"], pending)
    # keep what they said the first time, the reason is usually in there
    said = " ".join(filter(None, [pending and pending["reason"], heard["english"]]))[:1000]
    if amount and amount > MAX_AMOUNT:
        return JSONResponse({"error": "That is too big for this box, keep it under 10 lakh"}, 422)
    if not item or not amount:
        status, lines = ("need_amount", prompts.NEED_AMOUNT) if item else ("need_item", prompts.NEED_ITEM)
        failed = []
        if item and not serious:  # no gossip when someone is ill
            line, english, failed = await brain.ask_price(client, item, lang, ctx.roast_level)
            lines = {"en-IN": english, lang: line}
        return await ask_again(
            client, status, lines, lang, failed, heard=heard["own"],
            pending={"item": item, "amount_inr": amount, "reason": said},
        )

    summary = spending_summary([t.model_dump() for t in ctx.ledger], ctx.budget, datetime.now(IST))
    fits = budget_check(amount, summary)["fits"]
    # shop rules are for shop names, only the medicine ones are safe for items
    category = "medicine" if categorise(item) == "medicine" else None
    purchase = {"merchant": item, "category": category, "amount_inr": amount}
    reply = await give_verdict(
        client, "B", ctx, heard, lang, purchase, summary, said,
        brain.budget_fact(summary["left_in_budget"], fits), fits, start,
    )
    return reply | {"purchase": {"item": item, "amount_inr": amount, "category": reply["category"], "fits": fits}}


@app.post("/api/offer")
async def offer(body: OfferIn, request: Request):
    client = request.app.state.client
    found = best_offer(OFFERS, body.category, body.amount_inr)
    if not found:
        reply = await ask_again(client, "ok", prompts.NO_OFFER, body.lang)
        return reply | {"offer": None}

    saving, best = found
    gentle = body.gentle or body.category in NO_JOKES
    line, english, degraded = await brain.write_offer(
        client, brain.untag(body.item), body.amount_inr, best, saving, gentle, body.lang, body.roast_level
    )
    voice, failed = await say(client, line, body.lang)
    return {
        "status": "ok", "lang": body.lang, "line": line, "english": english,
        "offer": {"title": best["title"], "kind": best["kind"], "saving_inr": saving, "sample": True},
        "audio_b64": voice, "audio_mime": "audio/mpeg", "degraded": degraded + failed,
    }


STATIC = Path(__file__).resolve().parent.parent / "static"
if STATIC.is_dir():  # cloudflare serves these itself
    app.mount("/", StaticFiles(directory=STATIC, html=True))
