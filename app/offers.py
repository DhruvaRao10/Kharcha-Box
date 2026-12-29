import json
from pathlib import Path

# samples we wrote, not real offers
OFFERS = json.loads(Path(__file__).with_name("offers.json").read_text("utf-8"))


def offer_value(o, amount):
    if amount < o["min_spend_inr"]:
        return 0
    value = o["flat_inr"] if o["flat_inr"] is not None else amount * o["percent"] // 100
    if o["max_inr"] is not None:
        value = min(value, o["max_inr"])
    return min(value, amount)


def best_offer(offers, category, amount):
    scored = [(offer_value(o, amount), o) for o in offers if category in o["categories"]]
    scored = [x for x in scored if x[0] > 0]
    return max(scored, key=lambda x: x[0], default=None)
