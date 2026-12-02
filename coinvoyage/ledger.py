"""The Ledger is the heart of Coinvoyage.

Every way of adding money data (receipt, bank statement, chat message,
spreadsheet import) ends up calling the Ledger. It categorises, converts the
currency, checks for duplicates, and decides whether a human should review it.
The AI agent uses the Ledger's methods as its tools.
"""
from __future__ import annotations

import calendar
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from difflib import SequenceMatcher
from typing import Optional

from .categorise import Categoriser, merchant_key
from .config import category_kind, load_template
from .fx import FX, transfer_cost
from .models import Debt, Instalment, Transaction, Transfer
from .store import Store

REVIEW_CONFIDENCE = 0.6   # below this, ask the user to check the category


@dataclass
class AddResult:
    transaction: Transaction
    duplicate_of: Optional[int] = None
    alerts: list[str] = None


class Ledger:
    def __init__(self, store: Store, fx: Optional[FX] = None, llm=None):
        self.store = store
        self.fx = fx or FX(store)
        self.llm = llm
        self.template = load_template(store.get_setting("template", "international_student"))

    # ---------- setup ----------
    def setup(self, template_id: str, local_currency: Optional[str] = None,
              home_currency: Optional[str] = None, end_date: Optional[date] = None) -> None:
        """First-run setup. Picks a template and copies its default budgets."""
        self.store.set_setting("template", template_id)
        self.template = load_template(template_id)
        self.store.set_setting("local_currency", (local_currency or self.template.local_currency).upper())
        self.store.set_setting("home_currency", (home_currency or self.template.home_currency).upper())
        if end_date:
            self.store.set_setting("end_date", end_date.isoformat())
        for cat, amount in self.template.budgets.items():
            self.store.set_budget(cat, float(amount))
        self.store.set_setting("setup_done", True)

    @property
    def local(self) -> str:
        return self.store.get_setting("local_currency", self.template.local_currency)

    @property
    def home(self) -> str:
        return self.store.get_setting("home_currency", self.template.home_currency)

    def categoriser(self) -> Categoriser:
        return Categoriser(self.template, self.store.rules(), self.llm)

    # ---------- adding expenses ----------
    def add_expense(self, *, on: date, merchant: str, amount: float, currency: Optional[str] = None,
                    description: str = "", category: Optional[str] = None, items: Optional[list] = None,
                    source: str = "manual", kind: Optional[str] = None,
                    force_review: str = "") -> AddResult:
        currency = (currency or self.local).upper()
        reasons = []
        if force_review:
            reasons.append(force_review)

        if category:
            confidence = 1.0
        else:
            g = self.categoriser().guess(merchant, description, items)
            category, confidence = g.category, g.confidence
            if confidence < REVIEW_CONFIDENCE:
                reasons.append("Not sure about the category")

        amount_local = self.fx.convert(amount, on, currency, self.local)
        if amount_local is None:
            reasons.append(f"No exchange rate found for {currency} on {on.isoformat()}")

        dup = self.find_duplicate(on, merchant, amount, currency)
        if dup:
            reasons.append(f"Looks like a duplicate of expense #{dup}")

        tx = Transaction(
            date=on, merchant=merchant.strip(), amount=round(float(amount), 2), currency=currency,
            description=description, category=category, kind=kind or category_kind(category),
            source=source, amount_local=amount_local, items=items or [],
            status="review" if reasons else "ok", review_reason="; ".join(reasons),
        )
        self.store.add_transaction(tx)
        return AddResult(tx, dup, self.budget_alerts(on, category))

    def find_duplicate(self, on: date, merchant: str, amount: float, currency: str) -> Optional[int]:
        """Same amount, same currency, similar shop name, within one day."""
        key = merchant_key(merchant)
        for t in self.store.transactions(on - timedelta(days=1), on + timedelta(days=1)):
            if t.currency == currency.upper() and abs(t.amount - float(amount)) < 0.005:
                other = merchant_key(t.merchant)
                same_first_word = bool(key) and other.split()[:1] == key.split()[:1]
                if same_first_word or SequenceMatcher(None, other, key).ratio() > 0.75:
                    return t.id
        return None

    # ---------- the review list ----------
    def review_queue(self) -> list[Transaction]:
        return self.store.transactions(status="review")

    def resolve(self, tx_id: int, category: Optional[str] = None, learn: bool = True,
                delete: bool = False) -> None:
        """The user checked an item. If they changed the category, remember it."""
        tx = self.store.get_transaction(tx_id)
        if tx is None:
            return
        if delete:
            self.store.delete_transaction(tx_id)
            return
        fields = {"status": "ok", "review_reason": ""}
        if category:
            fields["category"] = category
            fields["kind"] = category_kind(category)
            if learn and merchant_key(tx.merchant):
                self.store.learn_rule(merchant_key(tx.merchant), category)
        self.store.update_transaction(tx_id, **fields)

    # ---------- money moving between countries ----------
    def add_transfer(self, t: Transfer) -> dict:
        self.store.add_transfer(t)
        return transfer_cost(self.fx, t).__dict__

    def transfer_report(self) -> dict:
        rows, total_cost = [], 0.0
        for t in self.store.transfers():
            c = transfer_cost(self.fx, t)
            rows.append({"id": t.id, "date": t.date.isoformat(), "sent": t.sent_amount,
                         "sent_currency": t.sent_currency, "received": t.received_amount,
                         "received_currency": t.received_currency, "provider": t.provider,
                         "fees": t.fees, **c.__dict__})
            total_cost += c.total_cost_received or 0
        return {"transfers": rows, "total_cost": round(total_cost, 2)}

    # ---------- instalments ----------
    def add_instalment(self, title: str, due: date, amount: float, currency: Optional[str] = None,
                       category: str = "Others", source: str = "manual") -> Instalment:
        return self.store.add_instalment(Instalment(title, due, amount, (currency or self.local).upper(),
                                                    category, False, source))

    def upcoming(self, today: Optional[date] = None, days: int = 60) -> list[dict]:
        today = today or date.today()
        out = []
        for i in self.store.instalments(include_paid=False):
            left = (i.due_date - today).days
            if left <= days:
                out.append({"id": i.id, "title": i.title, "due_date": i.due_date.isoformat(),
                            "amount": i.amount, "currency": i.currency, "days_left": left,
                            "overdue": left < 0, "due_soon": 0 <= left <= 7})
        return out

    # ---------- friends and flatmates ----------
    def add_debt(self, person: str, amount: float, direction: str, note: str = "",
                 currency: Optional[str] = None, on: Optional[date] = None) -> Debt:
        if direction not in ("they_owe", "i_owe"):
            raise ValueError("direction must be they_owe or i_owe")
        return self.store.add_debt(Debt(person.strip().title(), amount, (currency or self.local).upper(),
                                        direction, note, on or date.today()))

    def balances(self) -> list[dict]:
        """Net amount per person. Positive means they owe you."""
        net: dict[tuple, float] = defaultdict(float)
        for d in self.store.debts():
            sign = 1 if d.direction == "they_owe" else -1
            net[(d.person, d.currency)] += sign * d.amount
        return [{"person": p, "currency": c, "net": round(v, 2),
                 "summary": f"{p} owes you {abs(v):.2f} {c}" if v > 0 else f"You owe {p} {abs(v):.2f} {c}"}
                for (p, c), v in sorted(net.items()) if abs(v) >= 0.005]

    # ---------- budgets and summaries ----------
    def month_bounds(self, year: int, month: int) -> tuple[date, date]:
        return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])

    def spending_by_category(self, start: date, end: date, kind: Optional[str] = None) -> dict[str, float]:
        totals: dict[str, float] = defaultdict(float)
        for t in self.store.transactions(start, end):
            if kind and t.kind != kind:
                continue
            totals[t.category] += t.amount_local or 0
        return {k: round(v, 2) for k, v in sorted(totals.items(), key=lambda kv: -kv[1])}

    def budget_report(self, year: int, month: int) -> list[dict]:
        start, end = self.month_bounds(year, month)
        spent = self.spending_by_category(start, end, kind="everyday")
        rows = []
        for cat in sorted(set(self.store.budgets()) | set(spent)):
            b = self.store.budgets().get(cat)
            s = spent.get(cat, 0.0)
            rows.append({"category": cat, "budget": b, "spent": s,
                         "left": round(b - s, 2) if b is not None else None,
                         "percent": round(100 * s / b) if b else None})
        return sorted(rows, key=lambda r: -(r["spent"] or 0))

    def budget_alerts(self, on: date, category: str) -> list[str]:
        b = self.store.budgets().get(category)
        if not b:
            return []
        start, end = self.month_bounds(on.year, on.month)
        s = self.spending_by_category(start, end).get(category, 0)
        if s > b:
            return [f"Over budget: {category} is at {s:.2f} of {b:.2f} {self.local} this month"]
        if s > 0.8 * b:
            return [f"Heads up: {category} has used {round(100 * s / b)}% of its budget this month"]
        return []

    def monthly_totals(self, months: int = 6, today: Optional[date] = None) -> list[dict]:
        today = today or date.today()
        out = []
        y, m = today.year, today.month
        for _ in range(months):
            start, end = self.month_bounds(y, m)
            everyday = sum(self.spending_by_category(start, end, "everyday").values())
            one_off = sum(self.spending_by_category(start, end, "one_off").values())
            out.append({"month": start.strftime("%b %Y"), "everyday": round(everyday, 2),
                        "one_off": round(one_off, 2)})
            m -= 1
            if m == 0:
                y, m = y - 1, 12
        return list(reversed(out))

    def runway(self, today: Optional[date] = None) -> dict:
        """Will the money last until the end date (for example the end of a course)?"""
        today = today or date.today()
        end_s = self.store.get_setting("end_date")
        balance = 0.0
        for a in self.store.accounts():
            conv = self.fx.convert(a["balance"], today, a["currency"], self.local)
            balance += conv or 0
        history = [m["everyday"] for m in self.monthly_totals(3, today)[:-1] if m["everyday"] > 0]
        avg = sum(history) / len(history) if history else None
        result = {"balance": round(balance, 2), "currency": self.local, "avg_monthly_everyday": round(avg, 2) if avg else None,
                  "end_date": end_s}
        if not end_s or avg is None:
            result["message"] = "Add your account balances and an end date in Settings to see this."
            return result
        end = date.fromisoformat(end_s)
        months_left = max(0.0, (end - today).days / 30.44)
        due = sum(self.fx.convert(i.amount, today, i.currency, self.local) or 0
                  for i in self.store.instalments(include_paid=False) if i.due_date <= end)
        need = avg * months_left + due
        left_over = balance - need
        result.update({"months_left": round(months_left, 1), "instalments_due": round(due, 2),
                       "needed": round(need, 2), "left_over": round(left_over, 2),
                       "lasts": left_over >= 0})
        if avg > 0:
            result["money_runs_out"] = (today + timedelta(days=30.44 * max(0, (balance - due) / avg))).isoformat()
        return result

    # ---------- questions the agent can ask ----------
    def query(self, start: Optional[date] = None, end: Optional[date] = None,
              category: Optional[str] = None, merchant: Optional[str] = None) -> dict:
        rows = []
        for t in self.store.transactions(start, end):
            if category and t.category.lower() != category.lower():
                continue
            if merchant and merchant.lower() not in t.merchant.lower():
                continue
            rows.append(t)
        total = round(sum(t.amount_local or 0 for t in rows), 2)
        return {"count": len(rows), "total": total, "currency": self.local,
                "examples": [f"{t.date.isoformat()} {t.merchant} {t.amount:.2f} {t.currency} ({t.category})"
                             for t in rows[:8]]}

    def weekly_summary(self, today: Optional[date] = None) -> dict:
        today = today or date.today()
        start = today - timedelta(days=7)
        by_cat = self.spending_by_category(start, today)
        return {
            "period": f"{start.isoformat()} to {today.isoformat()}",
            "total": round(sum(by_cat.values()), 2), "currency": self.local,
            "by_category": by_cat,
            "to_review": len(self.review_queue()),
            "upcoming": self.upcoming(today, days=14),
            "balances": self.balances(),
            "budget": [r for r in self.budget_report(today.year, today.month) if r["percent"] and r["percent"] >= 80],
        }
