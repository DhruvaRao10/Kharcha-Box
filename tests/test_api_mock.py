import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app import sarvam
from app.main import app

TXN = {"id": "1", "ts": "2026-12-30T12:00:00+05:30", "merchant": "Swiggy",
       "category": "food_delivery", "amount_inr": 450}
CTX = {"txn": TXN, "ledger": [TXN], "budget": 15000}


def answers(score=0.2, emergency=0.0):
    return {"strength": {"score": score}, "emergency": {"noul": emergency},
            "essential": {"noul": 0.0}, "excuse_type": {"choice": "convenience"}}


@pytest.fixture
def api(monkeypatch):
    # fake sarvam, no network
    async def chat(client, system, user, schema, **kwargs):
        return {"line": "₹450 गए और ये बहाना है", "english": "weak"}

    async def prism(*args):
        return answers()

    async def transcribe(client, audio, mime, mode, language="unknown"):
        words = "I was tired" if mode == "translate" else "मैं थका हुआ था"
        return {"transcript": words, "language_code": "hi-IN", "language_probability": 1}

    async def speak(*args):
        return b"mp3"

    for name, fake in {"chat": chat, "prism": prism, "transcribe": transcribe, "speak": speak}.items():
        monkeypatch.setattr(sarvam, name, fake)
    with TestClient(app) as client:
        yield client


def send(api, ctx=CTX, **kwargs):
    kwargs.setdefault("files", {"audio": ("excuse.webm", b"clip", "audio/webm")})
    return api.post("/api/excuse", data={"context": json.dumps(ctx)}, **kwargs)


def breaks(product, status):
    async def fail(*args, **kwargs):
        raise sarvam.SarvamError(product, status)
    return fail


def test_payment(api):
    r = api.post("/api/payment", json={"merchant": "Swiggy", "amount_inr": 450, "ledger": [], "budget": 15000}).json()
    assert r["tone"] == "roast" and r["summary"]["spent_month"] == 450 and r["audio_b64"]


def test_excuse(api):
    r = send(api).json()
    assert (r["status"], r["leds"], r["verdict"], r["lang"]) == ("ok", 1, "bahana", "hi-IN")
    assert "ये बहाना नहीं चलेगा" in r["line"]
    assert r["heard"] == "मैं थका हुआ था" and r["heard_english"] == "I was tired"


def test_typed_excuse(api):
    r = api.post("/api/excuse", data={"context": json.dumps(CTX), "text": "i was tired"}).json()
    assert r["heard"] == "i was tired" and r["leds"] == 1


def test_nothing_heard(api, monkeypatch):
    async def silence(*args):
        return {"transcript": "", "language_code": None, "language_probability": None}
    monkeypatch.setattr(sarvam, "transcribe", silence)
    r = send(api).json()
    assert r["status"] == "not_heard" and "leds" not in r


def test_emergency_is_gentle(api, monkeypatch):
    async def prism(*args):
        return answers(score=0, emergency=0.9)
    monkeypatch.setattr(sarvam, "prism", prism)
    r = send(api).json()
    assert (r["leds"], r["verdict"]) == (3, "sahi")


def test_prism_down_gives_no_score(api, monkeypatch):
    monkeypatch.setattr(sarvam, "prism", breaks("prism", 503))
    r = send(api).json()
    assert r["score"] is None and r["leds"] is None and r["degraded"] == ["prism"]


def test_backups(api, monkeypatch):
    monkeypatch.setattr(sarvam, "chat", breaks("105b", 503))
    monkeypatch.setattr(sarvam, "speak", breaks("bulbul", None))
    r = send(api).json()
    assert r["line"] and r["audio_b64"] is None and r["degraded"] == ["105b", "bulbul"]


@pytest.mark.parametrize("product, status, words", [
    ("saaras", 503, "type it"),
    ("saaras", 402, "credits"),
    ("saaras", 403, "not working"),
])
def test_cant_hear(api, monkeypatch, product, status, words):
    monkeypatch.setattr(sarvam, "transcribe", breaks(product, status))
    r = send(api)
    assert r.status_code >= 500 and words in r.json()["error"]


def test_bad_input(api):
    assert send(api, files={"audio": ("a.webm", b"x" * (2 * 1024 * 1024 + 1), "audio/webm")}).status_code == 413
    assert send(api, ctx={"budget": 1}).status_code == 422
    assert api.post("/api/excuse", data={"context": json.dumps(CTX)}).status_code == 422
    assert api.post("/api/excuse", data={"context": json.dumps(CTX), "text": "x" * 501}).status_code == 422


@pytest.mark.parametrize("statuses, ok", [([429, 200], True), ([503, 503, 503], False), ([402], False)])
def test_retries(monkeypatch, statuses, ok):
    monkeypatch.setattr(sarvam, "SARVAM_API_KEY", "test")
    monkeypatch.setattr(sarvam, "RETRY_DELAYS_S", (0, 0))
    left = list(statuses)

    async def run():
        transport = httpx.MockTransport(lambda req: httpx.Response(left.pop(0), json={"answers": {}}))
        async with httpx.AsyncClient(transport=transport) as client:
            return await sarvam.prism(client, {}, {})

    if ok:
        assert asyncio.run(run()) == {}
    else:
        with pytest.raises(sarvam.SarvamError):
            asyncio.run(run())
    assert left == []


def test_missing_key(monkeypatch):
    monkeypatch.setattr(sarvam, "SARVAM_API_KEY", "")
    with TestClient(app) as client:
        r = send(client)
    assert r.status_code == 502 and "KEY" not in r.text
