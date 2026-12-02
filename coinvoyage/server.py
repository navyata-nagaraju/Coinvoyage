"""The web app: a small Flask server with a JSON API and one web page.

Run it with:  python -m coinvoyage serve
Then open http://localhost:5000 in your browser.
"""
from __future__ import annotations

import csv
import io
import os
import tempfile
import uuid
from datetime import date

from flask import Flask, jsonify, render_template, request, send_file

from .agent import Agent
from .config import all_categories, list_templates
from .importers.spreadsheet import import_tables, scan_workbook
from .ledger import Ledger
from .llm import get_llm
from .models import Transfer
from .policy import Claim, check_claim, load_policy
from .store import Store


def _d(s):
    return date.fromisoformat(s[:10]) if s else None


def create_app(db_path: str | None = None, llm="auto", fx=None) -> Flask:
    app = Flask(__name__, template_folder="web/templates", static_folder="web/static")
    store = Store(db_path or os.getenv("COINVOYAGE_DB", "coinvoyage.db"))
    model = get_llm() if llm == "auto" else llm
    ledger = Ledger(store, fx, model)
    agent = Agent(ledger, model)
    pending_imports: dict[str, tuple[str, list]] = {}

    def tx_json(t):
        return t.to_dict()

    @app.get("/")
    def index():
        return render_template("index.html")

    # ---------- setup and settings ----------
    @app.get("/api/state")
    def state():
        return jsonify({
            "setup_done": bool(store.get_setting("setup_done")),
            "templates": list_templates(),
            "template": store.get_setting("template", "international_student"),
            "local_currency": ledger.local, "home_currency": ledger.home,
            "end_date": store.get_setting("end_date"),
            "categories": ledger.template.categories,
            "all_categories": all_categories(),
            "budgets": store.budgets(), "accounts": store.accounts(),
            "ai_enabled": model is not None,
            "review_count": len(ledger.review_queue()),
        })

    @app.post("/api/setup")
    def setup():
        b = request.get_json(force=True)
        ledger.setup(b.get("template", "international_student"), b.get("local_currency"),
                     b.get("home_currency"), _d(b.get("end_date")))
        return jsonify({"ok": True})

    @app.post("/api/settings")
    def settings():
        b = request.get_json(force=True)
        for cat, amount in (b.get("budgets") or {}).items():
            if amount in (None, ""):
                store.db.execute("DELETE FROM budgets WHERE category=?", (cat,))
                store.db.commit()
            else:
                store.set_budget(cat, float(amount))
        for a in b.get("accounts") or []:
            if a.get("name"):
                store.set_account(a["name"], a.get("currency", ledger.local).upper(), float(a.get("balance") or 0))
        if "end_date" in b:
            store.set_setting("end_date", b["end_date"] or None)
        for key in ("local_currency", "home_currency"):
            if b.get(key):
                store.set_setting(key, b[key].upper())
        return jsonify({"ok": True})

    # ---------- overview ----------
    @app.get("/api/overview")
    def overview():
        today = date.today()
        month = request.args.get("month") or today.strftime("%Y-%m")
        y, m = int(month[:4]), int(month[5:7])
        start, end = ledger.month_bounds(y, m)
        everyday = ledger.spending_by_category(start, end, "everyday")
        one_off = ledger.spending_by_category(start, end, "one_off")
        return jsonify({
            "month": month, "currency": ledger.local,
            "everyday_total": round(sum(everyday.values()), 2),
            "one_off_total": round(sum(one_off.values()), 2),
            "budget": ledger.budget_report(y, m),
            "budget_total": round(sum(store.budgets().values()), 2),
            "history": ledger.monthly_totals(6, end),
            "upcoming": ledger.upcoming(today, 60),
            "balances": ledger.balances(),
            "runway": ledger.runway(today),
            "review_count": len(ledger.review_queue()),
            "recent": [tx_json(t) for t in store.transactions()[:8]],
            "one_off_all_time": ledger.spending_by_category(date(2000, 1, 1), date(2100, 1, 1), "one_off"),
        })

    # ---------- expenses ----------
    @app.get("/api/transactions")
    def transactions():
        month = request.args.get("month")
        if month:
            start, end = ledger.month_bounds(int(month[:4]), int(month[5:7]))
            rows = store.transactions(start, end)
        else:
            rows = store.transactions()
        return jsonify([tx_json(t) for t in rows])

    @app.post("/api/transactions")
    def add_transaction():
        b = request.get_json(force=True)
        res = ledger.add_expense(on=_d(b.get("date")) or date.today(), merchant=b["merchant"],
                                 amount=float(b["amount"]), currency=b.get("currency") or None,
                                 category=b.get("category") or None, description=b.get("description", ""))
        if b.get("split_with"):
            share = round(float(b["amount"]) / (len(b["split_with"]) + 1), 2)
            for person in b["split_with"]:
                ledger.add_debt(person, share, "they_owe", f"Share of {b['merchant']}", b.get("currency") or None)
        return jsonify({"transaction": tx_json(res.transaction), "alerts": res.alerts,
                        "duplicate_of": res.duplicate_of})

    @app.patch("/api/transactions/<int:tx_id>")
    def edit_transaction(tx_id):
        b = request.get_json(force=True)
        ledger.resolve(tx_id, category=b.get("category"), learn=b.get("learn", True))
        return jsonify({"ok": True})

    @app.delete("/api/transactions/<int:tx_id>")
    def delete_transaction(tx_id):
        store.delete_transaction(tx_id)
        return jsonify({"ok": True})

    @app.get("/api/review")
    def review():
        return jsonify([tx_json(t) for t in ledger.review_queue()])

    # ---------- the agent ----------
    @app.post("/api/documents")
    def documents():
        f = request.files.get("file")
        if not f:
            return jsonify({"error": "No file"}), 400
        out = agent.process_document(f.read(), f.filename or "upload", f.mimetype or "")
        return jsonify(out.__dict__)

    @app.post("/api/chat")
    def chat():
        msg = (request.get_json(force=True) or {}).get("message", "").strip()
        if not msg:
            return jsonify({"reply": "Type a message first."})
        return jsonify(agent.chat(msg).__dict__)

    # ---------- payments, friends, transfers ----------
    @app.get("/api/instalments")
    def instalments():
        return jsonify([{**i.__dict__, "due_date": i.due_date.isoformat()} for i in store.instalments()])

    @app.post("/api/instalments")
    def add_instalment():
        b = request.get_json(force=True)
        i = ledger.add_instalment(b["title"], _d(b["due_date"]), float(b["amount"]), b.get("currency") or None,
                                  b.get("category") or "Others")
        return jsonify({"id": i.id})

    @app.post("/api/instalments/<int:inst_id>/paid")
    def instalment_paid(inst_id):
        b = request.get_json(silent=True) or {}
        store.set_instalment_paid(inst_id, b.get("paid", True))
        if b.get("paid", True) and b.get("record_expense", True):
            i = next((x for x in store.instalments() if x.id == inst_id), None)
            if i:
                ledger.add_expense(on=date.today(), merchant=i.title, amount=i.amount, currency=i.currency,
                                   category=i.category, source="instalment")
        return jsonify({"ok": True})

    @app.get("/api/debts")
    def debts():
        return jsonify({"balances": ledger.balances(),
                        "entries": [{**d.__dict__, "date": d.date.isoformat() if d.date else None}
                                    for d in store.debts()]})

    @app.post("/api/debts")
    def add_debt():
        b = request.get_json(force=True)
        d = ledger.add_debt(b["person"], float(b["amount"]), b["direction"], b.get("note", ""),
                            b.get("currency") or None)
        return jsonify({"id": d.id})

    @app.post("/api/debts/settle")
    def settle():
        return jsonify({"settled": store.settle_person(request.get_json(force=True)["person"])})

    @app.get("/api/transfers")
    def transfers():
        return jsonify(ledger.transfer_report())

    @app.post("/api/transfers")
    def add_transfer():
        b = request.get_json(force=True)
        cost = ledger.add_transfer(Transfer(_d(b["date"]), float(b["sent_amount"]), b["sent_currency"].upper(),
                                            float(b["received_amount"]), b["received_currency"].upper(),
                                            float(b.get("fees") or 0), b.get("provider", "")))
        return jsonify(cost)

    # ---------- spreadsheet import ----------
    @app.post("/api/import/scan")
    def import_scan():
        f = request.files.get("file")
        if not f:
            return jsonify({"error": "No file"}), 400
        tmp = os.path.join(tempfile.gettempdir(), f"cv_{uuid.uuid4().hex}.xlsx")
        f.save(tmp)
        try:
            cands = scan_workbook(tmp)
        except Exception as e:
            return jsonify({"error": f"Could not read that spreadsheet: {e}"}), 400
        token = uuid.uuid4().hex
        pending_imports[token] = (tmp, cands)
        return jsonify({"token": token, "tables": [c.preview() for c in cands]})

    @app.post("/api/import/commit")
    def import_commit():
        b = request.get_json(force=True)
        tmp, cands = pending_imports.pop(b["token"], (None, []))
        if not cands:
            return jsonify({"error": "Upload the file again"}), 400
        result = import_tables(ledger, cands, b.get("tables", {}), _d(b.get("fallback_date")))
        try:
            os.remove(tmp)
        except OSError:
            pass
        return jsonify(result)

    # ---------- company mode ----------
    @app.post("/api/company/check")
    def company_check():
        policy = load_policy(request.form.get("policy", "example_company"))
        f = request.files.get("file")
        if not f:
            return jsonify({"error": "Upload a CSV of claims"}), 400
        rows = list(csv.DictReader(io.StringIO(f.read().decode("utf-8-sig"))))
        out = []
        for r in rows:
            low = {k.lower().strip(): v for k, v in r.items()}
            claim = Claim(low.get("employee", ""), _d(low.get("date")), low.get("merchant", ""),
                          float(low.get("amount") or 0), low.get("category", "Others"),
                          low.get("description", ""), str(low.get("has_receipt", "yes")).lower() in ("yes", "y", "true", "1"))
            dec = check_claim(claim, policy)
            out.append({**{k: v for k, v in low.items()}, "decision": dec.decision, "reasons": dec.reasons})
        counts = {k: sum(1 for o in out if o["decision"] == k) for k in ("approve", "reject", "escalate")}
        return jsonify({"policy": policy.get("name"), "results": out, "counts": counts})

    # ---------- automation and export ----------
    @app.get("/api/summary/weekly")
    def weekly():
        return jsonify(ledger.weekly_summary())

    @app.get("/api/export.xlsx")
    def export():
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Expenses"
        ws.append(["Date", "Shop", "Amount", "Currency", f"Amount ({ledger.local})", "Category", "Kind", "Status"])
        for t in reversed(store.transactions()):
            ws.append([t.date, t.merchant, t.amount, t.currency, t.amount_local, t.category, t.kind, t.status])
        ws2 = wb.create_sheet("Payments due")
        ws2.append(["Due date", "Title", "Amount", "Currency", "Paid"])
        for i in store.instalments():
            ws2.append([i.due_date, i.title, i.amount, i.currency, "Yes" if i.paid else "No"])
        ws3 = wb.create_sheet("Transfers")
        ws3.append(["Date", "Sent", "Currency", "Received", "Currency", "Fees", "Real cost (received currency)"])
        for r in ledger.transfer_report()["transfers"]:
            ws3.append([r["date"], r["sent"], r["sent_currency"], r["received"], r["received_currency"], r["fees"],
                        r["total_cost_received"]])
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        return send_file(buf, as_attachment=True, download_name="coinvoyage_export.xlsx")

    @app.errorhandler(Exception)
    def on_error(e):
        from werkzeug.exceptions import HTTPException
        if isinstance(e, HTTPException):        # 404s and similar keep their normal status
            return e
        # Send the real reason to the page, so problems are easy to report and fix.
        app.logger.exception(e)
        return jsonify({"error": f"{type(e).__name__}: {e}"}), 500

    app.ledger = ledger
    app.agent = agent
    return app
