"""The Coinvoyage agent.

There are two ways in:

1. process_document(): a file arrives (photo, PDF, CSV or spreadsheet).
   The agent runs a fixed set of steps, like a small flowchart:

       read -> decide what it is -> act with the right tool -> check -> done

   Every step is written to a trace, so the user can see exactly what the
   agent did and why.

2. chat(): the user types a message such as "Paid 12 pounds for Sam's
   groceries, he owes me". The model chooses which tools to call, the code
   runs them against the Ledger, and the model replies in plain English.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Optional

from .importers.bank_csv import read_statement
from .ledger import Ledger
from .models import Transfer
from .prompts import load_prompt

MAX_TOOL_STEPS = 6
MIN_CONFIDENCE = 0.7

# ---------------------------------------------------------------------------
# Tool descriptions the model sees. Each one maps to a Ledger method below.
# ---------------------------------------------------------------------------
TOOLS = [
    {"name": "add_expense", "description": "Record money the user spent.",
     "parameters": {"type": "object", "properties": {
         "date": {"type": "string", "description": "YYYY-MM-DD"},
         "merchant": {"type": "string"}, "amount": {"type": "number"},
         "currency": {"type": "string", "description": "Three-letter code. Leave out for local currency."},
         "category": {"type": "string", "description": "One of the listed categories, or leave out to auto-detect."},
         "description": {"type": "string"}},
         "required": ["date", "merchant", "amount"]}},
    {"name": "record_debt", "description": "Record money owed between the user and another person.",
     "parameters": {"type": "object", "properties": {
         "person": {"type": "string"}, "amount": {"type": "number"},
         "direction": {"type": "string", "enum": ["they_owe", "i_owe"],
                       "description": "they_owe: the person owes the user. i_owe: the user owes the person."},
         "currency": {"type": "string"}, "note": {"type": "string"}},
         "required": ["person", "amount", "direction"]}},
    {"name": "settle_up", "description": "Mark everything with a person as paid back.",
     "parameters": {"type": "object", "properties": {"person": {"type": "string"}}, "required": ["person"]}},
    {"name": "add_transfer", "description": "Record money moved from one currency to another.",
     "parameters": {"type": "object", "properties": {
         "date": {"type": "string"}, "sent_amount": {"type": "number"}, "sent_currency": {"type": "string"},
         "received_amount": {"type": "number"}, "received_currency": {"type": "string"},
         "fees": {"type": "number", "description": "Fees in the sent currency"}, "provider": {"type": "string"}},
         "required": ["date", "sent_amount", "sent_currency", "received_amount", "received_currency"]}},
    {"name": "add_instalment", "description": "Add a payment that is due on a future date, such as rent or tuition.",
     "parameters": {"type": "object", "properties": {
         "title": {"type": "string"}, "due_date": {"type": "string"}, "amount": {"type": "number"},
         "currency": {"type": "string"}, "category": {"type": "string"}},
         "required": ["title", "due_date", "amount"]}},
    {"name": "mark_instalment_paid", "description": "Mark an upcoming payment as paid.",
     "parameters": {"type": "object", "properties": {
         "title_contains": {"type": "string", "description": "Part of the payment title"}},
         "required": ["title_contains"]}},
    {"name": "query_spending", "description": "Total spending, optionally filtered by dates, category or shop.",
     "parameters": {"type": "object", "properties": {
         "start_date": {"type": "string"}, "end_date": {"type": "string"},
         "category": {"type": "string"}, "merchant": {"type": "string"}}}},
    {"name": "budget_status", "description": "Budget against actual spending for a month.",
     "parameters": {"type": "object", "properties": {"month": {"type": "string", "description": "YYYY-MM"}}}},
    {"name": "upcoming_payments", "description": "Payments due in the next N days.",
     "parameters": {"type": "object", "properties": {"days": {"type": "integer"}}}},
    {"name": "money_owed", "description": "Who owes the user money and whom the user owes."},
    {"name": "set_budget", "description": "Set the monthly budget for a category.",
     "parameters": {"type": "object", "properties": {
         "category": {"type": "string"}, "monthly_amount": {"type": "number"}},
         "required": ["category", "monthly_amount"]}},
]


def _d(s: Optional[str]) -> Optional[date]:
    return date.fromisoformat(s[:10]) if s else None


@dataclass
class AgentResult:
    reply: str
    trace: list[dict] = field(default_factory=list)
    needs_review: bool = False


class Agent:
    def __init__(self, ledger: Ledger, llm=None, extract_prompt_version: Optional[str] = None):
        self.ledger = ledger
        self.llm = llm
        self.extract_version = extract_prompt_version

    # ------------------------------------------------------------------
    # Tools: the only way the model can change or read data.
    # ------------------------------------------------------------------
    def run_tool(self, name: str, args: dict) -> Any:
        L = self.ledger
        cats = set(L.template.categories)
        if name == "add_expense":
            cat = args.get("category") if args.get("category") in cats else None
            res = L.add_expense(on=_d(args["date"]) or date.today(), merchant=args["merchant"],
                                amount=float(args["amount"]), currency=args.get("currency"),
                                category=cat, description=args.get("description", ""), source="chat")
            t = res.transaction
            return {"id": t.id, "category": t.category, "amount_local": t.amount_local,
                    "status": t.status, "review_reason": t.review_reason, "alerts": res.alerts}
        if name == "record_debt":
            d = L.add_debt(args["person"], float(args["amount"]), args["direction"],
                           args.get("note", ""), args.get("currency"))
            return {"id": d.id, "balances": L.balances()}
        if name == "settle_up":
            return {"settled_entries": L.store.settle_person(args["person"])}
        if name == "add_transfer":
            t = Transfer(_d(args["date"]) or date.today(), float(args["sent_amount"]), args["sent_currency"].upper(),
                         float(args["received_amount"]), args["received_currency"].upper(),
                         float(args.get("fees") or 0), args.get("provider", ""))
            return L.add_transfer(t)
        if name == "add_instalment":
            cat = args.get("category") if args.get("category") in cats else "Others"
            i = L.add_instalment(args["title"], _d(args["due_date"]), float(args["amount"]),
                                 args.get("currency"), cat, source="chat")
            return {"id": i.id}
        if name == "mark_instalment_paid":
            for i in L.store.instalments(include_paid=False):
                if args["title_contains"].lower() in i.title.lower():
                    L.store.set_instalment_paid(i.id)
                    return {"marked_paid": i.title}
            return {"error": "No unpaid instalment matches that title"}
        if name == "query_spending":
            return L.query(_d(args.get("start_date")), _d(args.get("end_date")),
                           args.get("category"), args.get("merchant"))
        if name == "budget_status":
            m = args.get("month") or date.today().strftime("%Y-%m")
            y, mo = int(m[:4]), int(m[5:7])
            return L.budget_report(y, mo)
        if name == "upcoming_payments":
            return L.upcoming(days=int(args.get("days") or 30))
        if name == "money_owed":
            return L.balances()
        if name == "set_budget":
            L.store.set_budget(args["category"], float(args["monthly_amount"]))
            return {"ok": True}
        return {"error": f"Unknown tool {name}"}

    # ------------------------------------------------------------------
    # Chat: the model plans, the code acts.
    # ------------------------------------------------------------------
    def chat(self, message: str, today: Optional[date] = None) -> AgentResult:
        if self.llm is None:
            return AgentResult("Add a Gemini API key in your .env file to chat with Coinvoyage. "
                               "You can still upload statements and add expenses by hand.")
        today = today or date.today()
        L = self.ledger
        system = load_prompt("agent").format(today=today.isoformat(), local=L.local, home=L.home,
                                             categories=", ".join(L.template.categories))
        contents = [{"role": "user", "parts": [{"text": message}]}]
        trace = []
        for _ in range(MAX_TOOL_STEPS):
            try:
                reply = self.llm.chat_with_tools(system, contents, TOOLS)
            except Exception as e:      # show the real reason in the chat instead of a blank server error
                trace.append({"step": "error", "detail": str(e)})
                return AgentResult(f"The AI service returned an error: {e}", trace, True)
            contents.append(reply)
            calls = [p["functionCall"] for p in reply["parts"] if "functionCall" in p]
            if not calls:
                text = " ".join(p.get("text", "") for p in reply["parts"] if not p.get("thought")).strip()
                return AgentResult(text or "Done.", trace,
                                   any(s.get("result", {}).get("status") == "review" for s in trace
                                       if isinstance(s.get("result"), dict)))
            responses = []
            for call in calls:
                args = call.get("args") or {}
                try:
                    result = self.run_tool(call["name"], args)
                except Exception as e:     # tell the model, so it can fix its call or ask the user
                    result = {"error": str(e)}
                trace.append({"step": "tool", "tool": call["name"], "args": args, "result": result})
                fr = {"name": call["name"], "response": {"result": result}}
                if call.get("id"):
                    fr["id"] = call["id"]          # newer models match answers to calls by id
                responses.append({"functionResponse": fr})
            contents.append({"role": "user", "parts": responses})
        return AgentResult("I stopped after several steps. Please check the review list.", trace, True)

    # ------------------------------------------------------------------
    # Documents: a fixed pipeline with a visible trace.
    # ------------------------------------------------------------------
    def process_document(self, data: bytes, filename: str, mime: str = "") -> AgentResult:
        name = filename.lower()
        trace = [{"step": "received", "detail": filename}]

        if name.endswith(".csv"):
            return self._bank_statement(data, trace)
        if name.endswith((".xlsx", ".xlsm")):
            trace.append({"step": "decide", "detail": "Spreadsheet: open the Import page to choose tables"})
            return AgentResult("This looks like a spreadsheet. Use Import to pick which tables to bring in.", trace)

        if self.llm is None:
            return AgentResult("Reading photos and PDFs needs a Gemini API key in your .env file.", trace)

        mime = mime or ("application/pdf" if name.endswith(".pdf") else "image/jpeg")
        prompt = load_prompt("extract", self.extract_version)
        try:
            doc = self.llm.read_document(prompt, data, mime)
        except Exception as e:
            trace.append({"step": "read", "error": str(e)})
            return AgentResult(f"I could not read that file: {e}", trace, True)
        trace.append({"step": "read", "detail": doc})

        kind = (doc or {}).get("doc_type", "other")
        confidence = float((doc or {}).get("confidence") or 0)
        trace.append({"step": "decide", "detail": f"Document type: {kind}, confidence {confidence:.2f}"})

        if kind in ("receipt", "invoice"):
            return self._receipt(doc, confidence, trace)
        if kind == "payment_schedule":
            return self._schedule(doc, trace)
        if kind == "transfer":
            return self._transfer(doc, trace)
        trace.append({"step": "check", "detail": "Not a money document I know how to handle"})
        return AgentResult("I couldn't tell what this document is, so I didn't record anything.", trace, True)

    def _receipt(self, doc: dict, confidence: float, trace: list) -> AgentResult:
        missing = [k for k in ("merchant", "total") if not doc.get(k)]
        if missing:
            trace.append({"step": "check", "detail": f"Missing {', '.join(missing)}"})
            return AgentResult(f"I couldn't find the {' and '.join(missing)} on this receipt. "
                               "Please add it by hand.", trace, True)
        on = _d(doc.get("date"))
        reason = ""
        if on is None:
            on, reason = date.today(), "No date on the receipt"
        elif confidence < MIN_CONFIDENCE:
            reason = f"The receipt was hard to read (confidence {confidence:.2f})"
        res = self.ledger.add_expense(on=on, merchant=doc["merchant"], amount=float(doc["total"]),
                                      currency=doc.get("currency"), items=doc.get("items") or [],
                                      source="receipt", force_review=reason)
        t = res.transaction
        trace.append({"step": "act", "tool": "add_expense",
                      "detail": f"{t.merchant} {t.amount:.2f} {t.currency} as {t.category}"})
        trace.append({"step": "check", "detail": t.review_reason or "Looks good", "alerts": res.alerts})
        msg = f"Added {t.merchant}, {t.amount:.2f} {t.currency}, as {t.category}."
        if t.status == "review":
            msg += f" I've put it in your review list: {t.review_reason}."
        for a in res.alerts or []:
            msg += f" {a}."
        return AgentResult(msg, trace, t.status == "review")

    def _schedule(self, doc: dict, trace: list) -> AgentResult:
        added = []
        currency = doc.get("currency")
        for inst in doc.get("instalments") or []:
            due = _d(inst.get("due_date"))
            if not due or not inst.get("amount"):
                continue
            cat = "Rent" if "rent" in (inst.get("title", "") + (doc.get("merchant") or "")).lower() else \
                  "Tuition" if any(w in (inst.get("title", "") + (doc.get("merchant") or "")).lower()
                                   for w in ("tuition", "fee", "university")) else "Others"
            i = self.ledger.add_instalment(inst.get("title") or doc.get("merchant") or "Payment", due,
                                           float(inst["amount"]), currency, cat, source="document")
            added.append(f"{i.title} on {due.isoformat()}")
        trace.append({"step": "act", "tool": "add_instalment", "detail": added})
        if not added:
            return AgentResult("I found a payment schedule but no clear dates and amounts.", trace, True)
        return AgentResult(f"Added {len(added)} upcoming payments: " + "; ".join(added) +
                           ". I'll remind you a week before each one.", trace)

    def _transfer(self, doc: dict, trace: list) -> AgentResult:
        t = doc.get("transfer") or {}
        try:
            tr = Transfer(_d(doc.get("date")) or date.today(), float(t["sent_amount"]), t["sent_currency"].upper(),
                          float(t["received_amount"]), t["received_currency"].upper(),
                          float(t.get("fees") or 0), t.get("provider") or doc.get("merchant") or "")
        except (KeyError, TypeError, ValueError):
            trace.append({"step": "check", "detail": "Transfer amounts missing"})
            return AgentResult("I couldn't read both amounts of this transfer.", trace, True)
        cost = self.ledger.add_transfer(tr)
        trace.append({"step": "act", "tool": "add_transfer", "detail": cost})
        msg = f"Recorded the transfer of {tr.sent_amount:,.2f} {tr.sent_currency}."
        if cost.get("total_cost_received") is not None:
            msg += (f" Compared with the market rate, it cost you about {cost['total_cost_received']:,.2f} "
                    f"{tr.received_currency} ({cost['total_cost_percent']}%), including fees.")
        return AgentResult(msg, trace)

    def _bank_statement(self, data: bytes, trace: list) -> AgentResult:
        try:
            rows, skipped = read_statement(data, self.ledger.local)
        except ValueError as e:
            trace.append({"step": "read", "error": str(e)})
            return AgentResult(str(e), trace, True)
        trace.append({"step": "read", "detail": f"{len(rows)} payments out, {skipped} payments in skipped"})
        added = review = dups = 0
        for r in rows:
            res = self.ledger.add_expense(on=r.date, merchant=r.description, amount=r.amount,
                                          currency=r.currency, source="csv")
            added += 1
            review += res.transaction.status == "review"
            dups += res.duplicate_of is not None
        trace.append({"step": "act", "tool": "add_expense", "detail": f"{added} expenses added"})
        trace.append({"step": "check", "detail": f"{review} need a look, {dups} possible duplicates"})
        return AgentResult(f"Added {added} payments from your statement. {review} are in your review list"
                           f"{f', including {dups} possible duplicates' if dups else ''}.", trace, review > 0)
