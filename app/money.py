import re
from collections import Counter
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))

NO_JOKES = {"medicine"}
ESSENTIAL = {"medicine", "rent", "bills", "education"}

# first match wins so medicine is on top, instamart before swiggy etc
RULES = [
    ("medicine", ["apollo", "pharmeasy", "1mg", "netmeds", "medplus", "pharmacy", "chemist",
                  "medical", "medicine", "hospital", "clinic", "doctor", "ambulance",
                  "nursing home", "dental", "dentist", "diagnostic", "pathology", "blood bank"]),
    ("groceries", ["instamart", "blinkit", "zepto", "bigbasket", "dmart", "jiomart", "kirana", "grocery"]),
    ("subscriptions", ["netflix", "spotify", "hotstar", "jiohotstar", "amazon prime", "prime video",
                       "youtube premium"]),
    ("food_delivery", ["swiggy", "zomato", "dominos", "domino's", "eatsure"]),
    ("shopping", ["myntra", "amazon", "flipkart", "ajio", "nykaa", "meesho", "croma", "decathlon"]),
    ("travel", ["uber", "ola", "rapido", "irctc", "indigo", "redbus", "makemytrip", "metro"]),
    ("entertainment", ["bookmyshow", "pvr", "inox", "steam", "playstation"]),
    ("rent", ["rent", "landlord", "nobroker"]),
    ("bills", ["electricity", "airtel", "jio", "bescom", "broadband", "recharge", "gas", "water bill"]),
    ("education", ["school", "college", "tuition", "udemy", "coursera", "exam"]),
]
CATEGORIES = [name for name, _ in RULES] + ["other"]


def categorise(merchant):
    for category, words in RULES:
        # whole words, or ola matches cola
        if re.search(rf"\b(?:{'|'.join(map(re.escape, words))})s?\b", merchant, re.I):
            return category
    return None  # prism decides


def merchant_key(merchant):
    return " ".join(merchant.lower().split())


def to_ist(ts):
    t = datetime.fromisoformat(ts) if isinstance(ts, str) else ts
    return t.replace(tzinfo=IST) if t.tzinfo is None else t.astimezone(IST)


def spending_summary(ledger, budget, now):
    now = to_ist(now)
    paid = [(to_ist(t["ts"]), t) for t in ledger if t["outcome"] != "dropped"]
    month = [t for ts, t in paid if (ts.year, ts.month) == (now.year, now.month)]
    week = [t for ts, t in paid if ts > now - timedelta(days=7)]

    spent = sum(t["amount_inr"] for t in month)
    category_month = Counter()
    for t in month:
        category_month[t["category"]] += t["amount_inr"]
    biggest = max(month, key=lambda t: t["amount_inr"], default=None)

    return {
        "spent_month": spent,
        "left_in_budget": budget - spent,  # neg = over budget
        "category_month": dict(category_month),
        "category_count_7d": dict(Counter(t["category"] for t in week)),
        "merchant_count_7d": dict(Counter(merchant_key(t["merchant"]) for t in week)),
        "biggest_this_month": biggest and {k: biggest[k] for k in ("merchant", "amount_inr")},
        "saved_total": sum(t["amount_inr"] for t in ledger if t["outcome"] == "dropped"),
    }


def budget_check(amount, summary):
    left = summary["left_in_budget"]
    return {"fits": amount <= left, "over_by": max(0, amount - left)}
