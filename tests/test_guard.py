import asyncio

import pytest

from app import brain, sarvam
from app.brain import numbers_ok, pick_language, script_ok


@pytest.mark.parametrize("line, ok", [
    ("₹1,250 gone", True),
    ("₹१२५० गए", True),  # hindi digits
    ("4th order", True),
    ("no numbers at all", True),
    ("you could have saved ₹5000", False),
])
def test_numbers(line, ok):
    assert numbers_ok(line, {1250, 4}) == ok


@pytest.mark.parametrize("line, lang, ok", [
    ("इस हफ़्ते का 4th order है, kitchen आपको miss कर रहा है।", "hi-IN", True),
    ("Swiggy को ₹450 diye aur 7 dino mein 4 baar, bhai tumhara kya hua?", "hi-IN", False),
    ("Another Swiggy order, very nice.", "hi-IN", False),
    ("આ week નો 4th order છે, kitchen ને ભૂલી ગયા?", "gu-IN", True),
    ("इस हफ़्ते का order है", "gu-IN", False),
    ("Another Swiggy order, yaar?", "en-IN", True),
    ("Coffee ke liye ₹380, aur kya?", "en-IN", False),
    ("Arre, impulse bol ke 450 rupees gone", "en-IN", False),
])
def test_script(line, lang, ok):
    assert script_ok(line, lang) == ok


def test_invented_number_falls_back(monkeypatch):
    calls = []

    async def bad_chat(*args, **kwargs):
        calls.append(1)
        return {"line": "₹9999 उड़ा दिए यार", "english": "x"}

    monkeypatch.setattr(sarvam, "chat", bad_chat)
    txn = {"merchant": "Swiggy", "category": "food_delivery", "amount_inr": 450}
    summary = {"left_in_budget": -50, "spent_month": 1050, "merchant_count_7d": {"swiggy": 1}}
    line, _, degraded = asyncio.run(brain.write_roast(None, txn, summary, "hi-IN", 1, False))
    assert len(calls) == 2
    assert "₹450" in line and "9999" not in line
    assert degraded == ["105b"]


@pytest.mark.parametrize("odds, category", [
    ({"medicine": 0.25, "other": 0.75}, "medicine"),
    ({"medicine": 0.01, "shopping": 0.49, "other": 0.5}, "other"),
    ({"medicine": 0.01, "shopping": 0.45, "travel": 0.4}, "other"),
])
def test_unknown_shop(monkeypatch, odds, category):
    async def fake_prism(*args):
        return {"category": {"probabilities": odds}}

    monkeypatch.setattr(sarvam, "prism", fake_prism)
    assert asyncio.run(brain.find_category(None, "Mystery Shop")) == (category, [])


@pytest.mark.parametrize("fixed, detected, probability, lang", [
    ("mr-IN", "hi-IN", 1, "mr-IN"),
    (None, "gu-IN", 0.9, "gu-IN"),
    (None, "gu-IN", None, "gu-IN"),
    (None, "mr-IN", 0.4, "hi-IN"),
    (None, "ta-IN", 1, "hi-IN"),
    (None, None, None, "hi-IN"),
])
def test_pick_language(fixed, detected, probability, lang):
    assert pick_language(fixed, detected, probability, "hi-IN") == lang
