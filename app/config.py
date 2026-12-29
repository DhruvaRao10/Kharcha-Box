import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

SARVAM_API_KEY = os.getenv("SARVAM_API_KEY", "").strip()

LANGUAGES = {
    "hi-IN": {"name": "Hindi", "speaker": "simran_enhi_customer"},
    "mr-IN": {"name": "Marathi", "speaker": "neha_mr_narration"},
    "gu-IN": {"name": "Gujarati", "speaker": "pooja_gu_conversational"},
    "en-IN": {"name": "English", "speaker": "zarina_en_conversation"},
}
