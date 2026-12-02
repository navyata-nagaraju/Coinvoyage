"""Imports an existing hand-made expense spreadsheet (.xlsx).

People's own trackers are messy: several small tables on one sheet, dates
written only on some rows, month names as dividers, totals mixed in. This
reader finds every table that has an item column and a price column, shows
a preview, and imports the tables the user ticks.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Optional

import openpyxl
from dateutil import parser as dateparser

ITEM_WORDS = {"item", "items", "shop", "shop name", "description", "merchant", "name", "expense", "details"}
PRICE_WORDS = {"price", "amount", "cost", "actual spent", "spent", "gbp", "inr", "usd", "eur", "total"}
DATE_WORDS = {"date", "due date", "day"}
CURRENCY_CODES = {"GBP", "INR", "USD", "EUR", "AUD", "CAD", "SGD", "AED", "NZD", "CNY", "JPY"}
MONTHS = {m.lower(): i for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June", "July", "August",
     "September", "October", "November", "December"], start=1)}
SKIP_WORDS = ("total", "sum", "grand total", "subtotal")


@dataclass
class TableCandidate:
    id: str
    sheet: str
    title: str
    header_row: int
    item_col: int
    price_cols: list[int]
    date_col: Optional[int]
    currency: Optional[str]
    col_currency: dict = field(default_factory=dict)
    rows: list[dict] = field(default_factory=list)

    def preview(self) -> dict:
        return {"id": self.id, "sheet": self.sheet, "title": self.title, "rows_found": len(self.rows),
                "currency": ("mixed: " + ", ".join(sorted(set(self.col_currency.values()))))
                if len(set(self.col_currency.values())) > 1 else self.currency, "has_dates": any(r["date"] for r in self.rows),
                "sample": [{**r, "date": r["date"].isoformat() if r["date"] else None} for r in self.rows[:5]]}


def _text(v) -> str:
    return str(v).strip() if v is not None else ""


def _number(v) -> Optional[float]:
    """Read a number, including simple formulas such as '=8.95+5.25'."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    s = _text(v).replace(",", "").replace("£", "").replace("₹", "")
    if not s:
        return None
    if s.startswith("="):
        expr = s[1:]
        if re.fullmatch(r"[0-9.+\-*/() ]+", expr):
            try:
                return float(eval(expr, {"__builtins__": {}}, {}))   # only digits and + - * / allowed
            except Exception:
                return None
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _date(v, year_hint: int) -> Optional[date]:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = _text(v)
    if not re.search(r"\d", s) or len(s) > 12:
        return None
    try:
        d = dateparser.parse(s, dayfirst=True, default=datetime(year_hint, 1, 1)).date()
        return d if 2000 <= d.year <= 2100 else None
    except (ValueError, OverflowError):
        return None


def _currency_from(header: str) -> Optional[str]:
    h = header.upper()
    for code in CURRENCY_CODES:
        if re.search(rf"\b{code}\b", h):
            return code
    if "£" in header:
        return "GBP"
    if "₹" in header:
        return "INR"
    return None


def scan_workbook(path, year_hint: Optional[int] = None) -> list[TableCandidate]:
    year_hint = year_hint or date.today().year
    wb = openpyxl.load_workbook(path, data_only=False)
    try:
        cached = openpyxl.load_workbook(path, data_only=True)
    except Exception:
        cached = None
    found: list[TableCandidate] = []
    for ws in wb.worksheets:
        cws = cached[ws.title] if cached else None
        used_cells: set[tuple[int, int]] = set()
        for row in ws.iter_rows(min_row=1, max_row=min(ws.max_row, 400)):
            for cell in row:
                word = _text(cell.value).lower()
                if word not in ITEM_WORDS or (cell.row, cell.column) in used_cells:
                    continue
                r, c = cell.row, cell.column
                price_cols, date_col, currency, col_currency = [], None, None, {}
                for cc in range(c + 1, c + 6):
                    h = _text(ws.cell(r, cc).value)
                    if h.lower() in PRICE_WORDS or _currency_from(h):
                        price_cols.append(cc)
                        if _currency_from(h):
                            col_currency[cc] = _currency_from(h)
                        currency = currency or _currency_from(h)
                    if h.lower() in DATE_WORDS and date_col is None:
                        date_col = cc
                for cc in (c - 1, c - 2):
                    if cc >= 1 and _text(ws.cell(r, cc).value).lower() in DATE_WORDS:
                        date_col = cc
                if not price_cols:
                    continue
                if date_col is None and c > 1:
                    # A column of dates with no header, just left of the item column.
                    hits = sum(1 for rr in range(r + 1, min(r + 60, ws.max_row + 1))
                               if _date(ws.cell(rr, c - 1).value, year_hint))
                    if hits >= 2:
                        date_col = c - 1
                title = _text(ws.cell(r - 1, c).value) if r > 1 else ""
                cand = TableCandidate(f"{ws.title}!{cell.coordinate}", ws.title, title or ws.title, r, c,
                                      price_cols, date_col, currency, col_currency)
                _read_rows(ws, cws, cand, year_hint)
                used_cells.add((r, c))
                if cand.rows:
                    found.append(cand)
    return found


def _read_rows(ws, cws, cand: TableCandidate, year_hint: int) -> None:
    current: Optional[date] = None
    blanks = 0
    rr = cand.header_row
    while blanks < 4 and rr < ws.max_row:
        rr += 1
        item = _text(ws.cell(rr, cand.item_col).value)
        if cand.date_col:
            dv = ws.cell(rr, cand.date_col).value
            month = MONTHS.get(_text(dv).lower())
            d = _date(dv, current.year if current else year_hint)
            if d:
                current = d
            elif month:
                year = current.year if current else year_hint
                if current and month < current.month:
                    year += 1
                current = date(year, month, 1)
        if not item:
            blanks += 1
            continue
        blanks = 0
        if item.lower().startswith(SKIP_WORDS):
            continue
        amount, row_currency = None, None
        for pc in cand.price_cols:
            raw = ws.cell(rr, pc).value
            val = _number(raw)
            if val is None and cws is not None:
                val = _number(cws.cell(rr, pc).value)
            if val:
                amount, row_currency = val, cand.col_currency.get(pc)
                break
        if not amount or amount <= 0:
            continue
        cand.rows.append({"item": item, "amount": round(amount, 2), "date": current, "currency": row_currency})


def import_tables(ledger, candidates: list[TableCandidate], chosen: dict[str, Optional[str]],
                  fallback_date: Optional[date] = None) -> dict:
    """Add the chosen tables to the ledger. `chosen` maps table id -> currency."""
    added, flagged = 0, 0
    for cand in candidates:
        if cand.id not in chosen:
            continue
        currency = chosen[cand.id] or cand.currency or ledger.local
        for row in cand.rows:
            row_currency = row.get("currency") if len(set(cand.col_currency.values())) > 1 else None
            on = row["date"] or fallback_date or date.today()
            res = ledger.add_expense(on=on, merchant=row["item"], amount=row["amount"], currency=row_currency or currency,
                                     source="import", description=f"Imported from {cand.sheet}",
                                     force_review="" if row["date"] else "No date in the spreadsheet")
            added += 1
            flagged += res.transaction.status == "review"
    return {"added": added, "to_review": flagged}
