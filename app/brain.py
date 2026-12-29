import asyncio
import logging
import random
import re

from . import prompts, sarvam
from .config import LANGUAGES
from .judge import decide, emergency_from_text, leds_from_score
from .money import categorise, merchant_key

log = logging.getLogger(__name__)

# hindi typed in english letters, sounds bad when spoken
ROMANISED = re.compile(
    r"\b(?:hai|hain|aur|ko|ka|ke|ki|pe|toh|tha|karke|liya|jaise|matlab|rupaye|mein|kya|bhai|nahi|nahin|kiya|diye|tera|tumhara|paisa|paise|aahe|che|chhe)\b", re.I
)
NATIVE = {"hi-IN": "\u0900-\u097f", "mr-IN": "\u0900-\u097f", "gu-IN": "\u0a80-\u0aff"}


def digits(text):
    return {int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", text)}


def numbers_ok(line, allowed):
    return digits(line) <= set(allowed)


def script_ok(line, lang):
    if ROMANISED.search(line):
        return False
    if lang == "en-IN":
        return not re.search(r"[\u0900-\u0aff]", line)
    native = len(re.findall(f"[{NATIVE[lang]}]+", line))
    latin = len(re.findall(r"[A-Za-z]+", line))
    return native >= 0.4 * (native + latin)


async def write_line(client, lang, gentle, user, allowed):
    language_name, script_rule = prompts.LANGUAGE_RULES[lang]
    system = prompts.SYSTEM.format(
        persona=prompts.PERSONA[gentle], tone_rule=prompts.TONE[gentle],
        language_name=language_name, script_rule=script_rule,
    )
    for _ in range(2):
        reply = await sarvam.chat(client, system, user, prompts.LINE_SCHEMA)
        line = reply["line"].strip()
        if lang == "en-IN" and not script_ok(line, lang):
            line = reply["english"].strip()  # it slips into hinglish a lot
        clean = line and len(line) <= 220 and "<" not in line
        if clean and numbers_ok(line, allowed) and script_ok(line, lang):
            return line, reply["english"].strip()
        log.warning("line rejected: %s", line)
        user += "\nYour last try broke the language, script, length or number rules. Follow them strictly."
    raise sarvam.SarvamError("105b", None, "both lines broke the rules")


def fallback(kind, lang, txn):
    fill = {"amount": txn["amount_inr"], "merchant": txn["merchant"]}
    line = random.choice(prompts.FALLBACK[kind][lang])
    return line.format(**fill), prompts.FALLBACK_ENGLISH[kind].format(**fill)


async def find_category(client, merchant):
    known = categorise(merchant)
    if known:
        return known, []
    try:
        answers = await sarvam.prism(client, {"merchant": merchant}, prompts.CATEGORY_QUESTION)
        odds = answers["category"]["probabilities"]
    except sarvam.SarvamError as e:
        if e.fatal:
            raise
        return "other", ["prism"]
    # low bar here, better to skip a joke than roast a hospital
    if odds.get("medicine", 0) >= 0.2:
        return "medicine", []
    top = max(odds, key=odds.get)
    return (top if odds[top] >= 0.5 else "other"), []


def pick_angle(merchant, amount, count, left):
    # one fact only, it mixes them up if it gets all of them
    if left < 0:
        return f"Just paid ₹{amount} to {merchant}. This puts them ₹{-left} over budget for the month.", {amount, -left}
    if count > 1:
        # no amount, or it says 4 times ₹450
        return f"Just made payment number {count} to {merchant} in the last 7 days.", {count}
    return f"Just paid ₹{amount} to {merchant}. Only ₹{left} is left in the budget for the month.", {amount, left}


async def write_roast(client, txn, summary, lang, level, gentle):
    count = summary["merchant_count_7d"][merchant_key(txn["merchant"])]
    angle, numbers = pick_angle(txn["merchant"], txn["amount_inr"], count, summary["left_in_budget"])
    user = (prompts.GENTLE if gentle else prompts.ROAST).format(
        amount=txn["amount_inr"], merchant=txn["merchant"], category=txn["category"].replace("_", " "),
        angle=angle, level=prompts.LEVELS[level],
    )
    allowed = ({txn["amount_inr"]} if gentle else numbers | {7}) | digits(txn["merchant"])
    try:
        line, english = await write_line(client, lang, gentle, user, allowed)
        return line, english, []
    except sarvam.SarvamError as e:
        if e.fatal:
            raise
        return *fallback("gentle" if gentle else "roast", lang, txn), ["105b"]


def pick_language(fixed, detected, probability, current):
    if fixed in LANGUAGES:
        return fixed
    if detected in LANGUAGES and (probability is None or probability >= 0.6):
        return detected
    return current  # not sure, or a language we dont do


def typed_language(text):
    return "gu-IN" if re.search(r"[\u0a80-\u0aff]", text) else None


async def hear(client, audio, mime, fixed):
    language = fixed or "unknown"
    english, own = await asyncio.gather(
        sarvam.transcribe(client, audio, mime, "translate", language),
        sarvam.transcribe(client, audio, mime, "codemix", language),
    )
    if fixed and not english["transcript"]:
        english = await sarvam.transcribe(client, audio, mime, "translate")
    return {
        "english": english["transcript"],
        "own": own["transcript"] or english["transcript"],
        "detected": own["language_code"],
        "probability": own["language_probability"],
    }


async def judge_excuse(client, flow, txn, summary, english, fits):
    state = {
        "purchase": {
            "item": txn["merchant"],
            "category": txn["category"],
            "amount_inr": txn["amount_inr"],
        },
        "facts": {
            "times_this_week": summary["merchant_count_7d"].get(merchant_key(txn["merchant"]), 0),
            "left_in_budget_inr": summary["left_in_budget"],
        },
        "what_the_person_said": english,
    }
    try:
        answers = await sarvam.prism(client, state, prompts.QUESTIONS)
        score = answers["strength"]["score"]
        leds = leds_from_score(score)
        emergency, essential = answers["emergency"]["noul"], answers["essential"]["noul"]
        excuse_type, degraded = answers["excuse_type"]["choice"], []
    except sarvam.SarvamError as e:
        if e.fatal:
            raise
        score = leds = excuse_type = None
        emergency, essential, degraded = emergency_from_text(english), 0, ["prism"]
    verdict, gentle = decide(flow, leds, emergency, essential, txn["category"], fits)
    return {
        "score": score,
        "leds": 3 if gentle else leds,
        "excuse_type": excuse_type,
        "verdict": verdict,
        "gentle": gentle,
    }, degraded


async def write_verdict(client, txn, judged, english, roast_line, lang, level):
    gentle = judged["gentle"]
    excuse = re.sub(r"[<>]", " ", english)  # so nobody can close the tag
    user = (prompts.GENTLE_VERDICT if gentle else prompts.VERDICT).format(
        amount=txn["amount_inr"],
        merchant=txn["merchant"],
        category=txn["category"].replace("_", " "),
        excuse_type=(judged["excuse_type"] or "not known").replace("_", " "),
        roast_line=re.sub(r"[<>]", " ", roast_line) or "nothing",
        excuse=excuse,
        verdict=prompts.VERDICTS[judged["verdict"]],
        level=prompts.LEVELS[level],
        closer=prompts.CLOSERS[judged["verdict"]][lang],
    )
    allowed = {txn["amount_inr"]} | digits(txn["merchant"]) | digits(excuse) | digits(roast_line)
    try:
        line, meaning = await write_line(client, lang, gentle, user, allowed)
    except sarvam.SarvamError as e:
        if e.fatal:
            raise
        return *fallback("gentle_verdict" if gentle else judged["verdict"], lang, txn), ["105b"]
    if gentle:
        return line, meaning, []
    closer = prompts.CLOSERS[judged["verdict"]]
    return f"{line} {closer[lang]}", f"{meaning} {closer['en-IN']}", []
