"""Saves everything in one SQLite file on the user's own computer.

SQLite is a small database that lives in a single file. Nothing is sent
anywhere, so people's money data stays private.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import Path
from typing import Iterable, Optional

from .models import Debt, Instalment, Transaction, Transfer

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT, merchant TEXT, description TEXT, amount REAL, currency TEXT,
    amount_local REAL, category TEXT, kind TEXT, source TEXT,
    status TEXT, review_reason TEXT, items TEXT
);
CREATE TABLE IF NOT EXISTS transfers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT, sent_amount REAL, sent_currency TEXT, received_amount REAL,
    received_currency TEXT, fees REAL, provider TEXT, note TEXT
);
CREATE TABLE IF NOT EXISTS instalments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT, due_date TEXT, amount REAL, currency TEXT, category TEXT,
    paid INTEGER, source TEXT
);
CREATE TABLE IF NOT EXISTS debts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    person TEXT, amount REAL, currency TEXT, direction TEXT, note TEXT,
    date TEXT, settled INTEGER
);
CREATE TABLE IF NOT EXISTS merchant_rules (merchant_key TEXT PRIMARY KEY, category TEXT);
CREATE TABLE IF NOT EXISTS budgets (category TEXT PRIMARY KEY, monthly REAL);
CREATE TABLE IF NOT EXISTS accounts (name TEXT PRIMARY KEY, currency TEXT, balance REAL);
CREATE TABLE IF NOT EXISTS fx_cache (day TEXT, base TEXT, quote TEXT, rate REAL,
    PRIMARY KEY (day, base, quote));
"""


def _d(value: Optional[str]) -> Optional[date]:
    return date.fromisoformat(value) if value else None


class Store:
    """All reads and writes to the database go through this class."""

    def __init__(self, path: str | Path = "coinvoyage.db"):
        self.path = str(path)
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.db.commit()

    # ---------- settings ----------
    def get_setting(self, key: str, default=None):
        row = self.db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return json.loads(row["value"]) if row else default

    def set_setting(self, key: str, value) -> None:
        self.db.execute("REPLACE INTO settings (key, value) VALUES (?, ?)", (key, json.dumps(value)))
        self.db.commit()

    # ---------- transactions ----------
    def add_transaction(self, t: Transaction) -> Transaction:
        cur = self.db.execute(
            """INSERT INTO transactions (date, merchant, description, amount, currency,
               amount_local, category, kind, source, status, review_reason, items)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (t.date.isoformat(), t.merchant, t.description, t.amount, t.currency,
             t.amount_local, t.category, t.kind, t.source, t.status, t.review_reason,
             json.dumps(t.items)),
        )
        self.db.commit()
        t.id = cur.lastrowid
        return t

    def _row_to_tx(self, r: sqlite3.Row) -> Transaction:
        return Transaction(
            id=r["id"], date=_d(r["date"]), merchant=r["merchant"], description=r["description"],
            amount=r["amount"], currency=r["currency"], amount_local=r["amount_local"],
            category=r["category"], kind=r["kind"], source=r["source"], status=r["status"],
            review_reason=r["review_reason"], items=json.loads(r["items"] or "[]"),
        )

    def get_transaction(self, tx_id: int) -> Optional[Transaction]:
        r = self.db.execute("SELECT * FROM transactions WHERE id=?", (tx_id,)).fetchone()
        return self._row_to_tx(r) if r else None

    def transactions(self, start: Optional[date] = None, end: Optional[date] = None,
                     status: Optional[str] = None) -> list[Transaction]:
        sql, args = "SELECT * FROM transactions WHERE 1=1", []
        if start:
            sql += " AND date >= ?"; args.append(start.isoformat())
        if end:
            sql += " AND date <= ?"; args.append(end.isoformat())
        if status:
            sql += " AND status = ?"; args.append(status)
        sql += " ORDER BY date DESC, id DESC"
        return [self._row_to_tx(r) for r in self.db.execute(sql, args)]

    def update_transaction(self, tx_id: int, **fields) -> None:
        allowed = {"date", "merchant", "description", "amount", "currency", "amount_local",
                   "category", "kind", "status", "review_reason"}
        sets = []
        args = []
        for k, v in fields.items():
            if k not in allowed:
                continue
            if isinstance(v, date):
                v = v.isoformat()
            sets.append(f"{k}=?")
            args.append(v)
        if sets:
            args.append(tx_id)
            self.db.execute(f"UPDATE transactions SET {', '.join(sets)} WHERE id=?", args)
            self.db.commit()

    def delete_transaction(self, tx_id: int) -> None:
        self.db.execute("DELETE FROM transactions WHERE id=?", (tx_id,))
        self.db.commit()

    # ---------- transfers ----------
    def add_transfer(self, t: Transfer) -> Transfer:
        cur = self.db.execute(
            """INSERT INTO transfers (date, sent_amount, sent_currency, received_amount,
               received_currency, fees, provider, note) VALUES (?,?,?,?,?,?,?,?)""",
            (t.date.isoformat(), t.sent_amount, t.sent_currency, t.received_amount,
             t.received_currency, t.fees, t.provider, t.note),
        )
        self.db.commit()
        t.id = cur.lastrowid
        return t

    def transfers(self) -> list[Transfer]:
        rows = self.db.execute("SELECT * FROM transfers ORDER BY date DESC")
        return [Transfer(id=r["id"], date=_d(r["date"]), sent_amount=r["sent_amount"],
                         sent_currency=r["sent_currency"], received_amount=r["received_amount"],
                         received_currency=r["received_currency"], fees=r["fees"],
                         provider=r["provider"], note=r["note"]) for r in rows]

    # ---------- instalments ----------
    def add_instalment(self, i: Instalment) -> Instalment:
        cur = self.db.execute(
            """INSERT INTO instalments (title, due_date, amount, currency, category, paid, source)
               VALUES (?,?,?,?,?,?,?)""",
            (i.title, i.due_date.isoformat(), i.amount, i.currency, i.category, int(i.paid), i.source),
        )
        self.db.commit()
        i.id = cur.lastrowid
        return i

    def instalments(self, include_paid: bool = True) -> list[Instalment]:
        sql = "SELECT * FROM instalments" + ("" if include_paid else " WHERE paid=0") + " ORDER BY due_date"
        return [Instalment(id=r["id"], title=r["title"], due_date=_d(r["due_date"]), amount=r["amount"],
                           currency=r["currency"], category=r["category"], paid=bool(r["paid"]),
                           source=r["source"]) for r in self.db.execute(sql)]

    def set_instalment_paid(self, inst_id: int, paid: bool = True) -> None:
        self.db.execute("UPDATE instalments SET paid=? WHERE id=?", (int(paid), inst_id))
        self.db.commit()

    # ---------- debts ----------
    def add_debt(self, d: Debt) -> Debt:
        cur = self.db.execute(
            """INSERT INTO debts (person, amount, currency, direction, note, date, settled)
               VALUES (?,?,?,?,?,?,?)""",
            (d.person, d.amount, d.currency, d.direction, d.note,
             d.date.isoformat() if d.date else None, int(d.settled)),
        )
        self.db.commit()
        d.id = cur.lastrowid
        return d

    def debts(self, include_settled: bool = False) -> list[Debt]:
        sql = "SELECT * FROM debts" + ("" if include_settled else " WHERE settled=0") + " ORDER BY date"
        return [Debt(id=r["id"], person=r["person"], amount=r["amount"], currency=r["currency"],
                     direction=r["direction"], note=r["note"], date=_d(r["date"]),
                     settled=bool(r["settled"])) for r in self.db.execute(sql)]

    def settle_person(self, person: str) -> int:
        cur = self.db.execute("UPDATE debts SET settled=1 WHERE lower(person)=lower(?) AND settled=0", (person,))
        self.db.commit()
        return cur.rowcount

    # ---------- learned rules, budgets, accounts ----------
    def learn_rule(self, merchant_key: str, category: str) -> None:
        self.db.execute("REPLACE INTO merchant_rules VALUES (?, ?)", (merchant_key, category))
        self.db.commit()

    def rules(self) -> dict[str, str]:
        return {r["merchant_key"]: r["category"] for r in self.db.execute("SELECT * FROM merchant_rules")}

    def set_budget(self, category: str, monthly: float) -> None:
        self.db.execute("REPLACE INTO budgets VALUES (?, ?)", (category, monthly))
        self.db.commit()

    def budgets(self) -> dict[str, float]:
        return {r["category"]: r["monthly"] for r in self.db.execute("SELECT * FROM budgets")}

    def set_account(self, name: str, currency: str, balance: float) -> None:
        self.db.execute("REPLACE INTO accounts VALUES (?, ?, ?)", (name, currency, balance))
        self.db.commit()

    def accounts(self) -> list[dict]:
        return [dict(r) for r in self.db.execute("SELECT * FROM accounts")]

    # ---------- exchange-rate cache ----------
    def cached_rate(self, day: str, base: str, quote: str) -> Optional[float]:
        r = self.db.execute("SELECT rate FROM fx_cache WHERE day=? AND base=? AND quote=?",
                            (day, base, quote)).fetchone()
        return r["rate"] if r else None

    def cache_rate(self, day: str, base: str, quote: str, rate: float) -> None:
        self.db.execute("REPLACE INTO fx_cache VALUES (?,?,?,?)", (day, base, quote, rate))
        self.db.commit()

    def clear_all(self, tables: Iterable[str] = ("transactions", "transfers", "instalments", "debts")) -> None:
        for t in tables:
            self.db.execute(f"DELETE FROM {t}")
        self.db.commit()
