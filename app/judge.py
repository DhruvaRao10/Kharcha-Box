import re

from .money import ESSENTIAL, NO_JOKES

EMERGENCY_WORDS = re.compile(
    r"\b(?:hospital|ambulance|accident|doctor|medicine|surgery|died|funeral|emergency)s?\b", re.I
)


def leds_from_score(score):
    return min(3, max(1, 1 + int(score + 0.5)))


def emergency_from_text(english):
    # only used when prism is down
    return 1.0 if EMERGENCY_WORDS.search(english) else 0.0


def decide(flow, leds, emergency_p, essential_p, category, fits):
    gentle = emergency_p >= 0.5 or category in NO_JOKES
    needed = gentle or essential_p >= 0.5 or category in ESSENTIAL

    if flow == "A":  # already paid
        verdict = {None: "chalega", 1: "bahana", 2: "chalega", 3: "sahi"}[leds]
        if gentle:
            verdict = "sahi"
    elif needed:
        verdict = "buy"
    elif leds == 3 and fits:
        verdict = "buy"
    elif leds == 1 or not fits:
        verdict = "drop"
    else:
        verdict = "wait"
    return verdict, gentle
