"""Fills a database with made-up example data, so people can try the app
straight away. None of this is anyone's real money."""
from __future__ import annotations

import random
from datetime import date, timedelta

from .ledger import Ledger
from .models import Transfer

SHOPS = [("Aldi", 18, 45), ("Tesco", 3, 20), ("Sainsbury's", 5, 35), ("Lidl", 12, 30), ("Greggs", 3, 7),
         ("Costa Coffee", 3, 6), ("Trainline", 8, 60), ("Stagecoach bus", 2.5, 5), ("Primark", 8, 30),
         ("Boots", 4, 20), ("Poundland", 2, 10), ("Circuit Laundry", 3.8, 6.1), ("Deliveroo", 12, 22), ("Odeon cinema", 8, 12), ("WHSmith", 3, 15)]


def load_demo(ledger: Ledger, today: date | None = None, seed: int = 7) -> None:
    rnd = random.Random(seed)
    today = today or date.today()
    if not ledger.store.get_setting("setup_done"):
        ledger.setup("international_student", "GBP", "INR", date(today.year + 1, 9, 30))
    start = date(today.year, today.month, 1) - timedelta(days=150)
    ledger.add_expense(on=start, merchant="UKVI visa application", amount=74879, currency="INR")
    ledger.add_expense(on=start + timedelta(days=1), merchant="Immigration health surcharge IHS", amount=156200, currency="INR")
    ledger.add_expense(on=start + timedelta(days=30), merchant="Air India flight ticket", amount=59243, currency="INR")
    ledger.add_expense(on=start + timedelta(days=40), merchant="Advance rent deposit", amount=250, currency="GBP")
    ledger.add_expense(on=start + timedelta(days=44), merchant="Dunelm bedding set", amount=18.75)
    ledger.add_expense(on=start + timedelta(days=45), merchant="Wilko kitchen bits", amount=61.16)
    d = start + timedelta(days=46)
    while d <= today:
        for _ in range(rnd.choice([0, 1, 1, 2])):
            name, lo, hi = rnd.choice(SHOPS)
            ledger.add_expense(on=d, merchant=name, amount=round(rnd.uniform(lo, hi), 2), source="demo")
        if d.day == 18:
            ledger.add_expense(on=d, merchant="Lebara Mobile", amount=10.00, source="demo")
            ledger.add_expense(on=d, merchant="Spotify", amount=5.99, source="demo")
        d += timedelta(days=1)
    ledger.add_expense(on=today - timedelta(days=3), merchant="Amazon", amount=23.99)   # unsure: goes to review
    ledger.add_expense(on=today - timedelta(days=2), merchant="ALDI STORES 123", amount=24.87)
    ledger.add_expense(on=today - timedelta(days=2), merchant="Aldi", amount=24.87)      # duplicate: goes to review
    ledger.add_transfer(Transfer(start + timedelta(days=20), 1_000_000, "INR", 7781.50, "GBP", 990, "Bank transfer"))
    ledger.add_transfer(Transfer(start + timedelta(days=80), 500_000, "INR", 3958.00, "GBP", 0, "Wise"))
    ledger.add_instalment("Rent instalment 3", today + timedelta(days=12), 3700, "GBP", "Rent")
    ledger.add_instalment("Tuition instalment 2", today + timedelta(days=40), 8900, "GBP", "Tuition")
    ledger.add_instalment("Rent instalment 4", today + timedelta(days=110), 2035, "GBP", "Rent")
    ledger.add_debt("Sam", 19.25, "they_owe", "Groceries")
    ledger.add_debt("Priya", 8.77, "i_owe", "Trip snacks")
    ledger.store.set_account("Current account", "GBP", 3450)
    ledger.store.set_account("Savings", "GBP", 16000)
