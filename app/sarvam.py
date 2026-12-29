# all the sarvam calls live here
import asyncio
import base64
import json
import logging
import random
from collections import OrderedDict

import httpx

from .config import LANGUAGES, SARVAM_API_KEY

log = logging.getLogger(__name__)

BASE_URL = "https://api.sarvam.ai"
TIMEOUT_S = 20
RETRY_STATUSES = {429, 502, 503}
RETRY_DELAYS_S = (0.5, 1.5)
AUDIO_CACHE_MAX = 100
audio_cache = OrderedDict()
KEYTERMS = ["Swiggy", "Zomato", "Blinkit", "Zepto", "Myntra", "EMI"]


class SarvamError(Exception):
    def __init__(self, product, status, detail=""):
        super().__init__(f"{product} failed ({status}): {detail}")
        self.product = product
        self.status = status  # None = timeout or bad reply
        self.detail = detail
        self.fatal = status in (402, 403)  # no credits or bad key, no point carrying on


async def _post(client, product, path, **kwargs):
    if not SARVAM_API_KEY:
        raise SarvamError(product, 403, "SARVAM_API_KEY is not set")
    headers = {"api-subscription-key": SARVAM_API_KEY}
    for attempt in range(len(RETRY_DELAYS_S) + 1):
        try:
            res = await client.post(BASE_URL + path, headers=headers, timeout=TIMEOUT_S, **kwargs)
        except httpx.HTTPError as e:
            raise SarvamError(product, None, type(e).__name__) from e
        if res.status_code in RETRY_STATUSES and attempt < len(RETRY_DELAYS_S):
            await asyncio.sleep(RETRY_DELAYS_S[attempt] + random.uniform(0, 0.25))
            continue
        break
    if res.status_code != 200:
        # body only, headers have the key
        log.error("%s returned %s: %s", product, res.status_code, res.text[:1000])
        raise SarvamError(product, res.status_code, res.text[:1000])
    try:
        return res.json()
    except ValueError as e:
        raise SarvamError(product, None, "reply was not JSON") from e


async def chat(client, system, user, schema, temperature=0.8, max_tokens=500):
    data = await _post(client, "105b", "/v2/chat/completions", json={
        "model": "sarvam-105b-conversations",
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": temperature,
        "max_tokens": max_tokens,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "reply", "strict": True, "schema": schema},
        },
    })
    try:
        reply = json.loads(data["choices"][0]["message"]["content"])
        if not all(key in reply for key in schema["required"]):
            raise ValueError("missing fields")
        return reply
    except (KeyError, IndexError, TypeError, ValueError) as e:
        raise SarvamError("105b", None, f"unusable reply: {e}") from e


async def prism(client, state, questions):
    data = await _post(client, "prism", "/v2/systemone", json={
        "model": "sarvam-prism", "state": state, "questions": questions,
    })
    answers = data.get("answers") or {}
    if set(questions) - set(answers):
        raise SarvamError("prism", None, "some answers are missing")
    return answers


async def transcribe(client, audio, mime, mode, language="unknown"):
    # translate = english, codemix = what they actually said
    mime = mime.split(";")[0].strip()
    ext = {"audio/mpeg": "mp3", "audio/mp4": "m4a"}.get(mime, mime.split("/")[-1])
    data = await _post(
        client, "saaras", "/speech-to-text",
        files={"file": (f"excuse.{ext}", audio, mime)},
        data={
            "model": "saaras:v4",
            "mode": mode,
            "language_code": language,
            "keyterms": json.dumps(KEYTERMS),
        },
    )
    return {
        "transcript": (data.get("transcript") or "").strip(),
        "language_code": data.get("language_code"),
        "language_probability": data.get("language_probability"),
    }


async def speak(client, text, language, pace=1.1):
    speaker = LANGUAGES[language]["speaker"]
    key = (text, language, speaker, pace)
    if key in audio_cache:
        audio_cache.move_to_end(key)
        return audio_cache[key]
    data = await _post(client, "bulbul", "/text-to-speech", json={
        "text": text,
        "language_code": language,
        "model": "bulbul:v4-flash",
        "speaker": speaker,
        "pace": pace,
        "temperature": 0.7,
        "enable_preprocessing": True,
        "output_audio_codec": "mp3",
        "speech_sample_rate": 24000,
    })
    try:
        audio = base64.b64decode(data["audios"][0])
    except (KeyError, IndexError, TypeError, ValueError) as e:
        raise SarvamError("bulbul", None, "no audio in the reply") from e
    audio_cache[key] = audio
    if len(audio_cache) > AUDIO_CACHE_MAX:
        audio_cache.popitem(last=False)
    return audio
