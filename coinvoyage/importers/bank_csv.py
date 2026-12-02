"""Reads bank statement CSV files from almost any bank.

Banks name their columns differently ("Date", "Transaction Date",
"Started Date"...). This reader looks for the most likely column for each
field, so most statements work with no setup. Contributors can add a
dedicated reader for their bank in this folder if the guess is wrong.
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import date
from typing import Optional

from dateutil import parser as dateparser

DATE_COLS = ["date", "transaction date", "started date", "completed date", "posted date", "value date", "booking date"]
DESC_COLS = ["name", "description", "merchant", "payee", "details", "narrative", "counter party",
             "transaction description", "reference"]
AMOUNT_COLS = ["amount", "value", "transaction amount", "local amount"]
OUT_COLS = ["paid out", "money out", "debit", "debit amount", "withdrawals"]
CURRENCY_COLS = ["currency", "local currency"]
CATEGORY_COLS = ["category"]


@dataclass
class StatementRow:
    date: date
    description: str
    amount: float           # positive number = money spent
    currency: Optional[str]
    bank_category: str = ""


def _find(headers: list[str], options: list[str]) -> Optional[str]:
    low = {h.lower().strip(): h for h in headers}
    for o in options:
        if o in low:
            return low[o]
    for o in options:
        for h_low, h in low.items():
            if o in h_low:
                return h
    return None


def _num(text) -> Optional[float]:
    if text is None:
        return None
    s = str(text).replace(",", "").replace("£", "").replace("₹", "").replace("$", "").replace("€", "").strip()
    if s in ("", "-"):
        return None
    if s.startswith("(") and s.endswith(")"):
        s = "-" + s[1:-1]
    try:
        return float(s)
    except ValueError:
        return None


def read_statement(content: bytes | str, default_currency: str = "GBP") -> tuple[list[StatementRow], int]:
    """Returns (spending rows, number of incoming payments skipped)."""
    text = content.decode("utf-8-sig", errors="replace") if isinstance(content, bytes) else content
    reader = csv.DictReader(io.StringIO(text))
    headers = reader.fieldnames or []
    c_date, c_desc = _find(headers, DATE_COLS), _find(headers, DESC_COLS)
    c_amt, c_out = _find(headers, AMOUNT_COLS), _find(headers, OUT_COLS)
    c_cur, c_cat = _find(headers, CURRENCY_COLS), _find(headers, CATEGORY_COLS)
    if not c_date or not c_desc or not (c_amt or c_out):
        raise ValueError(f"Could not find date, description and amount columns in: {headers}")

    raw = list(reader)
    rows, skipped = [], 0
    # Some banks show spending as negative numbers, others as positive.
    amounts = [_num(r.get(c_amt)) for r in raw] if c_amt else []
    negatives = sum(1 for a in amounts if a is not None and a < 0)
    spend_is_negative = negatives >= len([a for a in amounts if a is not None]) / 2 if amounts else True

    for r in raw:
        try:
            d = dateparser.parse(str(r[c_date]), dayfirst=True).date()
        except (ValueError, TypeError, OverflowError):
            continue
        if c_out:
            spent = _num(r.get(c_out))
            if not spent:
                skipped += 1
                continue
            amount = abs(spent)
        else:
            a = _num(r.get(c_amt))
            if a is None or a == 0:
                continue
            is_spend = a < 0 if spend_is_negative else a > 0
            if not is_spend:
                skipped += 1
                continue
            amount = abs(a)
        rows.append(StatementRow(d, str(r.get(c_desc, "")).strip(), round(amount, 2),
                                 (r.get(c_cur) or default_currency).strip().upper() if c_cur else default_currency,
                                 r.get(c_cat, "") if c_cat else ""))
    return rows, skipped
