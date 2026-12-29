import logging
import re

from . import prompts, sarvam
from .money import categorise, merchant_key

log = logging.getLogger(__name__)

# hindi typed in english letters, sounds bad when spoken
ROMANISED = re.compile(
    r"\b(?:hai|hain|aur|ko|mein|kya|bhai|nahi|nahin|kiya|diye|tera|tumhara|paisa|paise|aahe|che|chhe)\b", re.I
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
        clean = line and len(line) <= 220 and "<" not in line
        if clean and numbers_ok(line, allowed) and script_ok(line, lang):
            return line, reply["english"].strip()
        log.warning("line rejected: %s", line)
    raise sarvam.SarvamError("105b", None, "both lines broke the rules")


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


def pick_angle(merchant, count, left):
    # one fact only, it mixes them up if it gets all of them
    if left < 0:
        return f"This puts them ₹{-left} over budget for the month.", -left
    if count > 1:
        return (f"This is payment number {count} to {merchant} in the last 7 days. "
                "The earlier ones were different amounts."), count
    return f"Only ₹{left} is left in the budget for the rest of the month.", left


async def write_roast(client, txn, summary, lang, level, gentle):
    count = summary["merchant_count_7d"][merchant_key(txn["merchant"])]
    angle, number = pick_angle(txn["merchant"], count, summary["left_in_budget"])
    user = (prompts.GENTLE if gentle else prompts.ROAST).format(
        amount=txn["amount_inr"], merchant=txn["merchant"], category=txn["category"].replace("_", " "),
        angle=angle, level=prompts.LEVELS[level],
    )
    allowed = {txn["amount_inr"], number, 7} | digits(txn["merchant"])
    try:
        line, english = await write_line(client, lang, gentle, user, allowed)
        return line, english, []
    except sarvam.SarvamError as e:
        if e.fatal:
            raise
        kind = "gentle" if gentle else "roast"
        fill = {"amount": txn["amount_inr"], "merchant": txn["merchant"]}
        return (prompts.FALLBACK[kind][lang].format(**fill),
                prompts.FALLBACK_ENGLISH[kind].format(**fill), ["105b"])
