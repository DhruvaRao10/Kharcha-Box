from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field

from .config import LANGUAGES
from .money import CATEGORIES

Lang = Literal[tuple(LANGUAGES)]
Amount = Field(ge=1, le=1_000_000)


class Txn(BaseModel):
    id: str = Field(max_length=64)
    ts: AwareDatetime
    merchant: str = Field(min_length=1, max_length=60)
    category: Literal[tuple(CATEGORIES)]
    amount_inr: int = Amount
    outcome: Literal["none", "defended", "dropped"] = "none"
    leds: int | None = Field(default=None, ge=1, le=3)
    excuse_type: str | None = Field(default=None, max_length=40)


class Base(BaseModel):
    ledger: list[Txn] = Field(max_length=200)
    budget: int = Field(ge=0, le=100_000_000)
    lang: Lang = "hi-IN"
    lang_fixed: Lang | None = None
    roast_level: int = Field(default=1, ge=0, le=2)


class PaymentIn(Base):
    merchant: str = Field(min_length=1, max_length=60)
    amount_inr: int = Amount


class ExcuseContext(Base):
    txn: Txn
    roast_line: str = Field(default="", max_length=300)
