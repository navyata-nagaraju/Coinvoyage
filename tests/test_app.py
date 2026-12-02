"""Tests for the spreadsheet importer and the web API."""
from datetime import date
from pathlib import Path

import pytest

from coinvoyage.fx import FX
from coinvoyage.importers.spreadsheet import import_tables, scan_workbook
from coinvoyage.ledger import Ledger
from coinvoyage.server import create_app
from coinvoyage.store import Store

SAMPLE = Path(__file__).parent.parent / "examples" / "sample_tracker.xlsx"
RATES = {("INR", "GBP"): 1 / 125.5, ("GBP", "INR"): 125.5}


def test_finds_tables_in_messy_spreadsheet():
    tables = {t.title: t for t in scan_workbook(SAMPLE, 2026)}
    assert set(tables) == {"One-off costs", "Bills (UK)"}
    bills = tables["Bills (UK)"]
    assert len(bills.rows) == 10
    # Rows without their own date take the last date above them.
    lebara = next(r for r in bills.rows if r["item"] == "Lebara")
    assert lebara["date"] == date(2026, 10, 3)
    # The table with INR and GBP columns keeps each row's own currency.
    jacket = next(r for r in tables["One-off costs"].rows if r["item"] == "Winter jacket")
    assert jacket["currency"] == "GBP"


def test_import_adds_and_flags_undated_rows():
    store = Store(":memory:")
    L = Ledger(store, FX(store, lambda d, b, q: RATES.get((b, q))))
    L.setup("international_student")
    cands = scan_workbook(SAMPLE, 2026)
    out = import_tables(L, cands, {c.id: None for c in cands}, date(2026, 8, 1))
    assert out["added"] == 15
    visa = next(t for t in store.transactions() if t.merchant == "Visa fee")
    assert visa.category == "Visa & immigration" and visa.kind == "one_off" and visa.status == "review"


@pytest.fixture
def client(tmp_path):
    app = create_app(str(tmp_path / "t.db"), llm=None)
    app.ledger.fx.fetcher = lambda d, b, q: RATES.get((b, q))
    c = app.test_client()
    c.post("/api/setup", json={"template": "international_student", "local_currency": "GBP", "home_currency": "INR"})
    return c


def test_api_add_split_and_review(client):
    r = client.post("/api/transactions", json={"date": "2026-11-20", "merchant": "Aldi", "amount": 30,
                                               "split_with": ["Sam", "Priya"]}).get_json()
    assert r["transaction"]["category"] == "Groceries"
    debts = client.get("/api/debts").get_json()["balances"]
    assert {d["person"]: d["net"] for d in debts} == {"Priya": 10.0, "Sam": 10.0}
    client.post("/api/transactions", json={"date": "2026-11-21", "merchant": "Mystery Shop", "amount": 5})
    review = client.get("/api/review").get_json()
    assert [t["merchant"] for t in review] == ["Mystery Shop"]
    client.patch(f"/api/transactions/{review[0]['id']}", json={"category": "Gifts"})
    assert client.get("/api/review").get_json() == []


def test_api_overview_and_export(client):
    assert client.get("/api/overview?month=2026-11").status_code == 200
    assert client.get("/api/summary/weekly").status_code == 200
    r = client.get("/api/export.xlsx")
    assert r.status_code == 200 and r.data[:2] == b"PK"


def test_chat_without_key_explains(client):
    r = client.post("/api/chat", json={"message": "hi"}).get_json()
    assert "Gemini API key" in r["reply"]
