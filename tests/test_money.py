import pytest

from app.money import budget_check, categorise, spending_summary

NOW = "2026-12-30T12:00:00+05:30"


def txn(ts, amount, merchant="Swiggy", category="food_delivery", outcome="none"):
    return {"id": "x", "ts": ts, "merchant": merchant, "category": category,
            "amount_inr": amount, "outcome": outcome, "leds": None, "excuse_type": None}


@pytest.mark.parametrize("merchant, category", [
    ("Swiggy", "food_delivery"),
    ("Swiggy Instamart", "groceries"),
    ("AMAZON", "shopping"),
    ("Amazon Prime", "subscriptions"),
    ("Apollo Pharmacy", "medicine"),
    ("Ola Cabs", "travel"),
    ("Coca Cola Store", None),
    ("Sharma Traders", None),
])
def test_categorise(merchant, category):
    assert categorise(merchant) == category


def test_month_starts_at_midnight_ist():
    ledger = [
        txn("2026-11-30T18:29:59Z", 100),  # 23:59 nov 30 ist
        txn("2026-11-30T18:30:00Z", 200),  # 00:00 dec 1 ist
    ]
    assert spending_summary(ledger, 1000, NOW)["spent_month"] == 200


def test_dropped_is_saved_not_spent():
    s = spending_summary([txn(NOW, 450), txn(NOW, 4000, outcome="dropped")], 15000, NOW)
    assert s["spent_month"] == 450
    assert s["left_in_budget"] == 14550
    assert s["saved_total"] == 4000
    assert s["merchant_count_7d"] == {"swiggy": 1}
    assert s["biggest_this_month"] == {"merchant": "Swiggy", "amount_inr": 450}


def test_last_7_days():
    ledger = [
        txn("2026-12-23T11:59:00+05:30", 1),  # just too old
        txn("2026-12-23T12:01:00+05:30", 1),
        txn(NOW, 1, merchant=" swiggy "),
    ]
    s = spending_summary(ledger, 100, NOW)
    assert s["merchant_count_7d"] == {"swiggy": 2}
    assert s["category_count_7d"] == {"food_delivery": 2}


def test_empty_ledger():
    s = spending_summary([], 15000, NOW)
    assert (s["spent_month"], s["left_in_budget"], s["saved_total"]) == (0, 15000, 0)
    assert s["biggest_this_month"] is None


def test_budget_check():
    s = spending_summary([txn(NOW, 12900)], 15000, NOW)
    assert budget_check(2100, s) == {"fits": True, "over_by": 0}
    assert budget_check(4000, s) == {"fits": False, "over_by": 1900}


def test_already_over_budget():
    s = spending_summary([txn(NOW, 16000)], 15000, NOW)
    assert s["left_in_budget"] == -1000
    assert budget_check(500, s) == {"fits": False, "over_by": 1500}
