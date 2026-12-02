"""Plain data shapes used across Coinvoyage.

Each class is one kind of record the app keeps. They are dataclasses, which
means Python writes the boring __init__ and __repr__ code for us.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import date
from typing import Optional


@dataclass
class Transaction:
    """One expense, for example a supermarket receipt or a bank card payment."""
    date: date
    merchant: str
    amount: float                 # in the currency it was paid in
    currency: str                 # three-letter code, e.g. "GBP" or "INR"
    description: str = ""
    category: str = "Others"
    kind: str = "everyday"        # "everyday" or "one_off" (visa, flights, deposits...)
    source: str = "manual"        # manual, receipt, csv, chat, import
    amount_local: Optional[float] = None  # converted to the user's local currency
    status: str = "ok"            # "ok" or "review"
    review_reason: str = ""
    items: list = field(default_factory=list)
    id: Optional[int] = None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["date"] = self.date.isoformat()
        return d


@dataclass
class Transfer:
    """Money sent from one currency to another, e.g. INR at home to GBP abroad."""
    date: date
    sent_amount: float
    sent_currency: str
    received_amount: float
    received_currency: str
    fees: float = 0.0             # fees charged, in the sent currency
    provider: str = ""
    note: str = ""
    id: Optional[int] = None


@dataclass
class Instalment:
    """A payment due on a date, such as a rent or tuition instalment."""
    title: str
    due_date: date
    amount: float
    currency: str
    category: str = "Others"
    paid: bool = False
    source: str = "manual"
    id: Optional[int] = None


@dataclass
class Debt:
    """Money between the user and a friend or flatmate.

    direction is "they_owe" when the friend owes the user,
    and "i_owe" when the user owes the friend.
    """
    person: str
    amount: float
    currency: str
    direction: str
    note: str = ""
    date: Optional[date] = None
    settled: bool = False
    id: Optional[int] = None
