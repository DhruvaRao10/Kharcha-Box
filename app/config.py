import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

SARVAM_API_KEY = os.getenv("SARVAM_API_KEY", "").strip()
DAILY_TURN_CAP = int(os.getenv("DAILY_TURN_CAP") or 300)

PRESETS = [
    {"merchant": "Swiggy", "amount_inr": 450},
    {"merchant": "Myntra", "amount_inr": 2199},
    {"merchant": "Blinkit", "amount_inr": 310},
    {"merchant": "Apollo Pharmacy", "amount_inr": 640},
]

LANGUAGES = {
    "hi-IN": {"name": "Hindi", "speaker": "simran_enhi_customer"},
    "mr-IN": {"name": "Marathi", "speaker": "neha_mr_narration"},
    "gu-IN": {"name": "Gujarati", "speaker": "pooja_gu_conversational"},
    "kn-IN": {"name": "Kannada", "speaker": "chaitra_kn_conversation"},
    "en-IN": {"name": "English", "speaker": "zarina_en_conversation"},
}
