"""Tests for the core engine. Run with:  python -m pytest

None of these tests need the internet or an API key. Exchange rates come
from a fake function and the AI model is a FakeLLM with scripted answers.
"""
from datetime import date

import pytest

from coinvoyage.agent import Agent
from coinvoyage.fx import FX
from coinvoyage.ledger import Ledger
from coinvoyage.llm import FakeLLM, parse_json
from coinvoyage.models import Transfer
from coinvoyage.policy import Claim, check_claim, load_policy
from coinvoyage.store import Store

RATES = {("INR", "GBP"): 1 / 125.51, ("GBP", "INR"): 125.51, ("EUR", "GBP"): 0.85}


def fake_fetch(day, base, quote):
    return RATES.get((base, quote))


@pytest.fixture
def ledger():
    store = Store(":memory:")
    L = Ledger(store, FX(store, fake_fetch))
    L.setup("international_student", end_date=date(2027, 9, 30))
    return L


def test_categorises_known_shops(ledger):
    cases = {"ALDI": "Groceries", "Sainsbury's (chicken, onion)": "Groceries", "Lebara Mobile": "Phone & internet",
             "Trainline (torquay trip)": "Transport", "Claude subscription": "Subscriptions",
             "Primark(scarf, lip balm)": "Clothing", "IHS Payment": "Visa & immigration",
             "Circuit Laundry": "Laundry", "Starbucks": "Eating out"}
    c = ledger.categoriser()
    for shop, expected in cases.items():
        assert c.guess(shop).category == expected, shop


def test_unknown_shop_goes_to_review(ledger):
    res = ledger.add_expense(on=date(2026, 11, 3), merchant="Zxq Traders", amount=9.99)
    assert res.transaction.status == "review"
    assert "category" in res.transaction.review_reason


def test_learns_from_correction(ledger):
    res = ledger.add_expense(on=date(2026, 11, 3), merchant="Zxq Traders", amount=9.99)
    ledger.resolve(res.transaction.id, category="Household")
    again = ledger.add_expense(on=date(2026, 11, 20), merchant="ZXQ TRADERS", amount=4.00)
    assert again.transaction.category == "Household"
    assert again.transaction.status == "ok"


def test_converts_currency_on_the_day(ledger):
    res = ledger.add_expense(on=date(2026, 7, 1), merchant="Croma laptop", amount=125510, currency="INR")
    assert res.transaction.amount_local == pytest.approx(1000.0, abs=0.01)
    assert res.transaction.category == "Electronics"
    assert res.transaction.kind == "one_off"


def test_spots_duplicates(ledger):
    ledger.add_expense(on=date(2026, 11, 3), merchant="Aldi", amount=24.87)
    dup = ledger.add_expense(on=date(2026, 11, 4), merchant="ALDI Exeter", amount=24.87)
    assert dup.duplicate_of is not None
    assert dup.transaction.status == "review"


def test_transfer_cost_matches_spreadsheet_example(ledger):
    cost = ledger.add_transfer(Transfer(date(2026, 7, 1), 1_000_000, "INR", 7781.5, "GBP", fees=990))
    assert cost["should_have_received"] == pytest.approx(7967.49, abs=0.05)
    assert cost["hidden_cost_received"] == pytest.approx(185.99, abs=0.05)
    assert cost["total_cost_received"] > cost["hidden_cost_received"]


def test_debts_net_per_person(ledger):
    ledger.add_debt("kumar", 19.25, "they_owe")
    ledger.add_debt("Kumar", 5.00, "i_owe")
    (b,) = ledger.balances()
    assert b["person"] == "Kumar" and b["net"] == pytest.approx(14.25)
    ledger.store.settle_person("kumar")
    assert ledger.balances() == []


def test_upcoming_instalments_and_budget(ledger):
    ledger.add_instalment("Rent instalment 3", date(2027, 1, 8), 3700, "GBP", "Rent")
    up = ledger.upcoming(today=date(2027, 1, 2))
    assert up[0]["due_soon"] and up[0]["days_left"] == 6
    for _ in range(5):
        ledger.add_expense(on=date(2026, 11, 10), merchant=f"Aldi {_}", amount=45.0)
    rows = {r["category"]: r for r in ledger.budget_report(2026, 11)}
    assert rows["Groceries"]["spent"] == pytest.approx(225.0)
    assert rows["Groceries"]["left"] == pytest.approx(-25.0)


def test_one_off_costs_do_not_count_as_everyday(ledger):
    ledger.add_expense(on=date(2026, 11, 1), merchant="Flight ticket Air India", amount=500)
    ledger.add_expense(on=date(2026, 11, 2), merchant="Tesco", amount=20)
    month = ledger.monthly_totals(1, today=date(2026, 11, 30))[0]
    assert month["everyday"] == 20 and month["one_off"] == 500


def test_runway(ledger):
    ledger.store.set_account("Savings", "GBP", 10000)
    for m in (9, 10, 11):
        ledger.add_expense(on=date(2026, m, 5), merchant="Tesco", amount=500)
    r = ledger.runway(today=date(2026, 12, 1))
    assert r["avg_monthly_everyday"] == pytest.approx(500)
    assert r["lasts"] is True


def test_policy_decisions():
    policy = load_policy("example_company")
    ok = check_claim(Claim("Ana", date(2026, 11, 2), "Pret", 9.5, "Eating out"), policy, date(2026, 11, 10))
    assert ok.decision == "approve"
    meal = check_claim(Claim("Ana", date(2026, 11, 2), "Nandos", 41, "Eating out"), policy, date(2026, 11, 10))
    assert meal.decision == "reject"
    beer = check_claim(Claim("Ben", date(2026, 11, 3), "Pub", 12, "Eating out", "team beer"), policy, date(2026, 11, 10))
    assert beer.decision == "reject"
    big = check_claim(Claim("Cy", date(2026, 11, 3), "Dell", 900, "Electronics", "monitor"), policy, date(2026, 11, 10))
    assert big.decision == "escalate"


def test_agent_reads_receipt_with_fake_model(ledger):
    llm = FakeLLM(json_answers=[{"doc_type": "receipt", "merchant": "Sainsbury's", "date": "2026-11-16",
                                 "currency": "GBP", "total": 31.46, "items": [], "confidence": 0.95}])
    out = Agent(ledger, llm).process_document(b"fake image", "receipt.jpg")
    t = ledger.store.transactions()[0]
    assert t.merchant == "Sainsbury's" and t.amount == 31.46 and t.category == "Groceries"
    assert "Added" in out.reply and [s["step"] for s in out.trace][-1] == "check"


def test_agent_reads_payment_schedule(ledger):
    llm = FakeLLM(json_answers=[{"doc_type": "payment_schedule", "merchant": "Student Homes Ltd", "currency": "GBP",
                                 "instalments": [{"title": "Rent instalment 3", "due_date": "2027-01-08", "amount": 3700},
                                                 {"title": "Rent instalment 4", "due_date": "2027-04-09", "amount": 2035}],
                                 "confidence": 0.9}])
    Agent(ledger, llm).process_document(b"pdf", "tenancy.pdf")
    titles = [i.title for i in ledger.store.instalments()]
    assert titles == ["Rent instalment 3", "Rent instalment 4"]
    assert ledger.store.instalments()[0].category == "Rent"


def test_agent_chat_uses_tools(ledger):
    steps = [
        {"role": "model", "parts": [
            {"functionCall": {"name": "add_expense", "args": {"date": "2026-11-23", "merchant": "Aldi", "amount": 30}}},
            {"functionCall": {"name": "record_debt", "args": {"person": "Sam", "amount": 15, "direction": "they_owe"}}}]},
        {"role": "model", "parts": [{"text": "Added Aldi £30 and Sam owes you £15."}]},
    ]
    out = Agent(ledger, FakeLLM(chat_steps=steps)).chat("Paid £30 at Aldi for me and Sam, split equally")
    assert [s["tool"] for s in out.trace] == ["add_expense", "record_debt"]
    assert ledger.balances()[0]["net"] == 15
    assert "Sam" in out.reply


def test_bank_csv_monzo_style(ledger):
    csv = ("Transaction ID,Date,Time,Type,Name,Emoji,Category,Amount,Currency\n"
           "tx1,03/11/2026,10:00,Card payment,ALDI,,Groceries,-24.87,GBP\n"
           "tx2,04/11/2026,11:00,Faster payment,Salary,,Income,500.00,GBP\n"
           "tx3,05/11/2026,12:00,Card payment,Lebara,,Bills,-10.00,GBP\n")
    out = Agent(ledger).process_document(csv.encode(), "statement.csv")
    names = sorted(t.merchant for t in ledger.store.transactions())
    assert names == ["ALDI", "Lebara"]
    assert "Added 2" in out.reply


def test_parse_json_strips_fences():
    assert parse_json('```json\n{"a": 1}\n```') == {"a": 1}
