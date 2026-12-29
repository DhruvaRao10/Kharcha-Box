import asyncio
import logging
import random
import re

from . import prompts, sarvam
from .config import LANGUAGES
from .judge import decide, emergency_from_text, leds_from_score
from .money import ESSENTIAL, categorise, merchant_key

log = logging.getLogger(__name__)

# hindi typed in english letters, sounds bad when spoken
ROMANISED = re.compile(
    r"\b(?:hai|hain|aur|ko|ka|ke|ki|pe|toh|tha|karke|liya|jaise|matlab|rupaye|mein|kya|bhai|nahi|nahin|kiya|diye|tera|tumhara|paisa|paise|aahe|che|chhe)\b", re.I
)
NATIVE = {"hi-IN": "\u0900-\u097f", "mr-IN": "\u0900-\u097f", "gu-IN": "\u0a80-\u0aff", "kn-IN": "\u0c80-\u0cff"}


def digits(text):
    return {int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", text)}


def numbers_ok(line, allowed):
    return digits(line) <= set(allowed)


def script_ok(line, lang):
    if ROMANISED.search(line):
        return False
    if lang == "en-IN":
        return not re.search(r"[\u0900-\u0dff]", line)
    # sometimes a stray malayalam or tamil word gets in, । is fine anywhere
    if re.search(f"(?![{NATIVE[lang]}\u0964])[\u0900-\u0dff]", line):
        return False
    native = len(re.findall(f"[{NATIVE[lang]}]+", line))
    latin = len(re.findall(r"[A-Za-z]+", line))
    return native >= 0.4 * (native + latin)


async def write_line(client, lang, gentle, user, allowed, must=frozenset(), chatty=False):
    language_name, script_rule = prompts.LANGUAGE_RULES[lang]
    system = prompts.SYSTEM.format(
        persona=prompts.PERSONA[gentle], tone_rule=prompts.TONE[gentle],
        language_name=language_name, script_rule=script_rule,
        length=prompts.CHATTY if chatty else prompts.SHORT,
    )
    for _ in range(2):
        reply = await sarvam.chat(client, system, user, prompts.LINE_SCHEMA, temperature=0.9 if chatty else 0.8)
        line = reply["line"].strip().strip('"')
        if lang == "en-IN" and not script_ok(line, lang):
            line = reply["english"].strip()  # it slips into hinglish a lot
        clean = line and len(line) <= (340 if chatty else 220) and "<" not in line
        if chatty and "?" not in line:
            clean = False  # it has to get to the question
        if clean and must <= digits(line) and numbers_ok(line, allowed) and script_ok(line, lang):
            return line, reply["english"].strip()
        log.warning("line rejected: %s", line)
        user += "\nYour last try broke the language, script, length or number rules. Follow them strictly."
    raise sarvam.SarvamError("105b", None, "both lines broke the rules")


def untag(text):
    return re.sub(r"[<>]", " ", text)  # so nobody can close the tag


def fallback(kind, lang, txn, **more):
    fill = {"amount": txn["amount_inr"], "merchant": txn["merchant"], **more}
    line = random.choice(prompts.FALLBACK[kind][lang])
    return line.format(**fill), prompts.FALLBACK_ENGLISH[kind].format(**fill)


def top_category(odds):
    # low bar here, better to skip a joke than roast a hospital
    if odds.get("medicine", 0) >= 0.2:
        return "medicine"
    top = max(odds, key=odds.get)
    return top if odds[top] >= 0.5 else "other"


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
    return top_category(odds), []


def wander():
    return prompts.WANDER.format(topic=random.choice(prompts.GOSSIP))


def pick_angle(merchant, amount, count, left):
    # one fact only, it mixes them up if it gets all of them
    if left < 0:
        return f"Just paid ₹{amount} to {merchant}. This puts them ₹{-left} over budget for the month.", {amount, -left}
    if count > 1:
        # spelled out, or it says 4 times ₹450
        return (
            f"Just paid ₹{amount} to {merchant}. This is their payment number {count} there in the last 7 days, "
            "the earlier ones were different amounts."
        ), {amount, count}
    return f"Just paid ₹{amount} to {merchant}. Only ₹{left} is left in the budget for the month.", {amount, left}


async def write_roast(client, txn, summary, lang, level, gentle):
    count = summary["merchant_count_7d"][merchant_key(txn["merchant"])]
    angle, numbers = pick_angle(txn["merchant"], txn["amount_inr"], count, summary["left_in_budget"])
    user = (prompts.GENTLE if gentle else prompts.ROAST).format(
        amount=txn["amount_inr"], merchant=txn["merchant"], category=txn["category"].replace("_", " "),
        angle=angle, level=prompts.LEVELS[level], wander=wander(),
    )
    allowed = ({txn["amount_inr"]} if gentle else numbers | {7}) | digits(txn["merchant"])
    try:
        must = set() if gentle else {txn["amount_inr"]}
        line, english = await write_line(client, lang, gentle, user, allowed, must, chatty=not gentle)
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
    # hindi and marathi share a script so those cant be told apart
    for lang in ("gu-IN", "kn-IN"):
        if re.search(f"[{NATIVE[lang]}]", text):
            return lang
    return None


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


async def extract_purchase(client, said, pending):
    pending = pending or {}
    known = ""
    if pending.get("item"):
        known = f"You just asked them the price of: {untag(pending['item'])}. A bare number is that price.\n"
    elif pending.get("amount_inr"):
        known = "You just asked them what they want to buy.\n"
    user = prompts.EXTRACT_USER.format(known=known, said=untag(said))
    found = await sarvam.chat(client, prompts.EXTRACT, user, prompts.PURCHASE_SCHEMA, temperature=0.1)
    item = untag(found["item"] or "").strip()[:60].strip() or pending.get("item")
    amount = found["amount_inr"]
    if not isinstance(amount, int) or amount < 1:
        amount = pending.get("amount_inr")
    return item, amount, bool(found.get("serious")) or categorise(item or "") == "medicine" or emergency_from_text(said) >= 0.5


async def ask_price(client, item, lang, level):
    user = prompts.ASK_PRICE.format(item=item, level=prompts.LEVELS[level], wander=wander())
    try:
        return *await write_line(client, lang, False, user, digits(item), chatty=True), []
    except sarvam.SarvamError as e:
        if e.fatal:
            raise
        return prompts.NEED_AMOUNT[lang], prompts.NEED_AMOUNT["en-IN"], ["105b"]


async def judge_excuse(client, flow, txn, summary, english, fits):
    purchase = {"item": txn["merchant"], "amount_inr": txn["amount_inr"]}
    questions = prompts.QUESTIONS
    if txn["category"]:
        purchase["category"] = txn["category"]
    else:
        questions = questions | {"category": prompts.ITEM_CATEGORY}
    state = {
        "purchase": purchase,
        "facts": {
            "times_this_week": summary["merchant_count_7d"].get(merchant_key(txn["merchant"]), 0),
            "left_in_budget_inr": summary["left_in_budget"],
        },
        "what_the_person_said": english,
    }
    category = txn["category"]
    try:
        answers = await sarvam.prism(client, state, questions)
        score = answers["strength"]["score"]
        leds = leds_from_score(score)
        emergency, essential = answers["emergency"]["noul"], answers["essential"]["noul"]
        excuse_type, degraded = answers["excuse_type"]["choice"], []
        category = category or top_category(answers["category"]["probabilities"])
    except sarvam.SarvamError as e:
        if e.fatal:
            raise
        score = leds = excuse_type = None
        emergency, essential, degraded = emergency_from_text(english), 0, ["prism"]
        category = category or categorise(txn["merchant"]) or "other"
    verdict, gentle = decide(flow, leds, emergency, essential, category, fits)
    return {
        "score": score,
        "leds": 3 if gentle else leds,
        "excuse_type": excuse_type,
        "verdict": verdict,
        "gentle": gentle,
        "category": category,
        "needed": gentle or essential >= 0.5 or category in ESSENTIAL,
    }, degraded


def budget_fact(left, fits):
    if fits:
        return f"₹{left} is left in the budget this month, so it fits."
    if left > 0:
        return f"Only ₹{left} is left in the budget this month, so it does not fit."
    return f"The budget for this month is already over by ₹{-left}." if left else "The budget is fully used up."


async def write_verdict(client, flow, txn, judged, english, context, lang, level):
    gentle, amount, name = judged["gentle"], txn["amount_inr"], txn["merchant"]
    kind = "needed" if flow == "B" and judged["needed"] else judged["verdict"]
    closer = prompts.CLOSERS[kind]
    if flow == "A":
        what, comfort = f"paid ₹{amount} to {name}", "the money was well spent"
    else:
        what = f"has not paid yet and is asking you first about spending ₹{amount} on {name}"
        comfort = "they should go ahead"
    excuse = untag(english)
    user = (prompts.GENTLE_VERDICT if gentle else prompts.VERDICT).format(
        what=what,
        comfort=comfort,
        context=context,
        category=judged["category"].replace("_", " "),
        excuse_type=(judged["excuse_type"] or "not known").replace("_", " "),
        excuse=excuse,
        verdict=prompts.VERDICTS[kind],
        level=prompts.LEVELS[level],
        closer=closer[lang],
    )
    allowed = {amount} | digits(name) | digits(excuse) | (set() if gentle else digits(context))
    try:
        line, meaning = await write_line(client, lang, gentle, user, allowed)
    except sarvam.SarvamError as e:
        if e.fatal:
            raise
        if gentle and flow == "A":
            kind = "gentle_verdict"
        return *fallback(kind, lang, txn), ["105b"]
    if gentle and flow == "A":
        return line, meaning, []
    # sometimes it says the ending itself
    line, meaning = line.replace(closer[lang], "").strip(), meaning.replace(closer["en-IN"], "").strip()
    return f"{line} {closer[lang]}".strip(), f"{meaning} {closer['en-IN']}".strip(), []


async def write_offer(client, item, amount, offer, saving, gentle, lang, level):
    user = (prompts.GENTLE_OFFER if gentle else prompts.OFFER).format(
        item=item, amount=amount, title=offer["title"], kind=offer["kind"], saving=saving, level=prompts.LEVELS[level]
    )
    allowed = {amount, saving} | digits(offer["title"]) | digits(item)
    try:
        return *await write_line(client, lang, gentle, user, allowed, must={saving}), []
    except sarvam.SarvamError as e:
        if e.fatal:
            raise
        txn = {"merchant": item, "amount_inr": amount}
        return *fallback("offer", lang, txn, title=offer["title"], saving=saving), ["105b"]
