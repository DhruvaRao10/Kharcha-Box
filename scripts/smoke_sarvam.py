# quick check that all the sarvam apis work, uses a few credits
import asyncio
import sys
import tempfile
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import sarvam  # noqa: E402
from app.config import LANGUAGES, SARVAM_API_KEY  # noqa: E402

OUT = Path(tempfile.gettempdir()) / "kharcha-smoke"

LINE_SCHEMA = {
    "type": "object",
    "properties": {"line": {"type": "string"}, "english": {"type": "string"}},
    "required": ["line", "english"],
    "additionalProperties": False,
}

QUESTIONS = {
    "strength": {
        "type": "score",
        "instructions": "How strong is the reason given in what_the_person_said for making this purchase?",
        "criteria": [
            "Weak: no real reason, off topic, or only wanting it",
            "Partial: some reason, but the purchase could be skipped, delayed or done more cheaply",
            "Strong: a specific and believable need that this purchase meets",
        ],
    },
    "emergency": {
        "type": "noul",
        "instructions": "Is this about medicine, health care or an emergency, such as an illness, an accident, a death in the family, or someone in danger?",
        "criteria": {"true": "Medical or an emergency", "false": "Anything else, including being broke, tired, sad or stressed"},
    },
    "essential": {
        "type": "noul",
        "instructions": "Is this something the person has to pay for, such as rent, bills, school fees or basic groceries?",
        "criteria": {"true": "Has to be paid", "false": "Optional or a want"},
    },
    "excuse_type": {
        "type": "choice",
        "instructions": "Which kind of reason is this?",
        "criteria": {
            "real_need": "Something is needed, broken or required",
            "sale": "It was on sale, or an offer was ending",
            "treat": "A reward, or feeling they deserve it",
            "social": "Friends, family, a party or pressure from others",
            "convenience": "Too tired, lazy or busy to do the cheaper thing",
            "impulse": "Just felt like it",
            "no_reason": "No reason given, or off topic",
        },
    },
}

SAMPLES = {
    "hi-IN": "यार, मैं office से late आया था और घर पर खाना नहीं था, इसलिए Swiggy से order कर दिया।",
    "mr-IN": "अरे, मला office मधून यायला उशीर झाला आणि घरी जेवण नव्हतं, म्हणून मी Swiggy वरून order केलं.",
    "gu-IN": "અરે, મને office થી આવતા મોડું થયું અને ઘરે જમવાનું નહોતું, એટલે મેં Swiggy થી order કર્યું.",
    "en-IN": "I got late at the office and there was no food at home, so I ordered from Swiggy.",
}


def report(ok, name, detail):
    print(f"{'PASS' if ok else 'FAIL'}  {name}: {detail}", flush=True)
    return ok


async def product_check(client):
    step = "1 105B"
    try:
        roast = await sarvam.chat(
            client,
            "You are a roast comic. Write ONE line, at most 25 words, mixing Hindi and English. "
            "Hindi words in Devanagari, English words in Latin letters. "
            'Return JSON: "line" is the spoken line, "english" is its plain English meaning.',
            "FACTS: paid ₹450 to Swiggy (food_delivery). Payments to Swiggy in the last 7 days: 4.",
            LINE_SCHEMA,
        )
        report(True, step, f"{roast['line']} ({roast['english']})")

        step = "2 Bulbul"
        mp3 = await sarvam.speak(client, roast["line"], "hi-IN")
        path = OUT / "roast.mp3"
        path.write_bytes(mp3)
        if not report(len(mp3) > 1000, step, f"{len(mp3)} bytes -> {path}"):
            return False

        step = "3 Saaras"
        english, own = await asyncio.gather(
            sarvam.transcribe(client, mp3, "audio/mpeg", "translate"),
            sarvam.transcribe(client, mp3, "audio/mpeg", "codemix"),
        )
        heard = bool(english["transcript"] and own["transcript"])
        report(heard, step, f"translate={english['transcript']!r} codemix={own['transcript']!r}")
        if not heard:
            return False

        step = "4 Prism"
        answers = await sarvam.prism(client, {
            "purchase": {"item": "Swiggy order", "category": "food_delivery", "amount_inr": 450},
            "facts": {"times_this_week": 4, "left_in_budget_inr": 2100},
            "what_the_person_said": english["transcript"],
        }, QUESTIONS)
        return report(True, step, (
            f"strength={answers['strength']['score']:.2f} "
            f"emergency={answers['emergency']['noul']:.2f} "
            f"essential={answers['essential']['noul']:.2f} "
            f"excuse_type={answers['excuse_type']['choice']}"
        ))
    except (sarvam.SarvamError, KeyError, TypeError, ValueError) as e:
        return report(False, step, repr(e))


async def language_check(client, code):
    # speak a line then see if saaras gets the same lang back
    name = f"5 {LANGUAGES[code]['name']}"
    try:
        mp3 = await sarvam.speak(client, SAMPLES[code], code)
        path = OUT / f"{code}.mp3"
        path.write_bytes(mp3)
        heard = await sarvam.transcribe(client, mp3, "audio/mpeg", "codemix")
        return report(heard["language_code"] == code, name, (
            f"detected {heard['language_code']} p={heard['language_probability']} "
            f"{heard['transcript']!r} -> {path}"
        ))
    except sarvam.SarvamError as e:
        return report(False, name, str(e))


async def main():
    sys.stdout.reconfigure(encoding="utf-8")
    if not SARVAM_API_KEY:
        return report(False, "key", "SARVAM_API_KEY is missing from .env")
    OUT.mkdir(exist_ok=True)
    async with httpx.AsyncClient() as client:
        results = await asyncio.gather(
            product_check(client), *(language_check(client, code) for code in LANGUAGES)
        )
    return all(results)


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main()) else 1)
