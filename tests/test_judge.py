import pytest

from app.judge import decide, emergency_from_text, leds_from_score


@pytest.mark.parametrize("score, leds", [(0, 1), (0.49, 1), (0.5, 2), (1.49, 2), (1.5, 3), (2, 3)])
def test_leds(score, leds):
    assert leds_from_score(score) == leds


@pytest.mark.parametrize("leds, verdict", [(None, "chalega"), (1, "bahana"), (2, "chalega"), (3, "sahi")])
def test_flow_a(leds, verdict):
    assert decide("A", leds, 0, 0, "shopping", True) == (verdict, False)


@pytest.mark.parametrize("leds, fits, verdict", [
    (3, True, "buy"),
    (3, False, "drop"),
    (2, True, "wait"),
    (2, False, "drop"),
    (1, True, "drop"),
    (1, False, "drop"),
    (None, True, "wait"),
    (None, False, "drop"),
])
def test_flow_b(leds, fits, verdict):
    assert decide("B", leds, 0, 0, "shopping", fits) == (verdict, False)


@pytest.mark.parametrize("flow, verdict", [("A", "sahi"), ("B", "buy")])
@pytest.mark.parametrize("emergency_p, category", [(0, "medicine"), (0.5, "travel")])
def test_medicine_and_emergency_always_gentle(flow, verdict, emergency_p, category):
    assert decide(flow, 1, emergency_p, 0, category, False) == (verdict, True)


@pytest.mark.parametrize("essential_p, category", [(0, "rent"), (0, "bills"), (0, "education"), (0.5, "other")])
def test_essentials_roasted_but_never_dropped(essential_p, category):
    assert decide("B", 1, 0, essential_p, category, False) == ("buy", False)
    assert decide("A", 1, 0, essential_p, category, False) == ("bahana", False)


def test_emergency_words():
    assert emergency_from_text("I had to call an ambulance") == 1
    assert emergency_from_text("I accidentally opened Myntra") == 0
