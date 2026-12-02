"""Currency conversion using the real exchange rate on the day you paid.

Rates come from the free Frankfurter service, which publishes European
Central Bank reference rates and needs no API key. Every rate is saved in
the local database, so each day is only downloaded once and the app keeps
working offline for dates it has already seen.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Callable, Optional

import requests

FRANKFURTER_URLS = [
    "https://api.frankfurter.app/{day}?from={base}&to={quote}",
    "https://api.frankfurter.dev/v1/{day}?base={base}&symbols={quote}",
]


def fetch_frankfurter(day: str, base: str, quote: str) -> Optional[float]:
    for url in FRANKFURTER_URLS:
        try:
            r = requests.get(url.format(day=day, base=base, quote=quote), timeout=8)
            if r.ok:
                return float(r.json()["rates"][quote])
        except Exception:
            continue
    return None


class FX:
    """Converts amounts between currencies.

    `fetcher` is the function that downloads a rate. Tests pass in a fake one,
    so they never need the internet.
    """

    def __init__(self, store, fetcher: Callable[[str, str, str], Optional[float]] = fetch_frankfurter):
        self.store = store
        self.fetcher = fetcher

    def rate(self, on: date, base: str, quote: str) -> Optional[float]:
        base, quote = base.upper(), quote.upper()
        if base == quote:
            return 1.0
        day = on.isoformat()
        cached = self.store.cached_rate(day, base, quote)
        if cached:
            return cached
        manual = (self.store.get_setting("manual_rates", {}) or {}).get(f"{base}{quote}")
        rate = self.fetcher(day, base, quote)
        if rate is None:
            # Weekends and holidays have no published rate, so try the days before.
            for back in range(1, 5):
                rate = self.fetcher((on - timedelta(days=back)).isoformat(), base, quote)
                if rate:
                    break
        if rate is None and manual:
            rate = float(manual)
        if rate:
            self.store.cache_rate(day, base, quote, rate)
        return rate

    def convert(self, amount: float, on: date, base: str, quote: str) -> Optional[float]:
        r = self.rate(on, base, quote)
        return round(amount * r, 2) if r else None


@dataclass
class TransferCost:
    """What a money transfer really cost, compared with the market rate."""
    market_rate: Optional[float]        # how many sent units per 1 received unit at market
    your_rate: float                    # how many sent units you actually paid per received unit
    should_have_received: Optional[float]
    received: float
    hidden_cost_received: Optional[float]   # lost through a worse rate, in received currency
    fees_sent: float
    fees_in_received: Optional[float]
    total_cost_received: Optional[float]
    total_cost_percent: Optional[float]


def transfer_cost(fx: FX, t) -> TransferCost:
    """Compare a transfer with the market rate on the same day.

    Example: you sent 10,00,000 INR and received 7,781.50 GBP. If the market
    rate was 125.51 INR per GBP, you should have received 7,967.49 GBP, so the
    rate cost you 185.99 GBP before any fees.
    """
    your_rate = t.sent_amount / t.received_amount if t.received_amount else 0.0
    mid = fx.rate(t.date, t.received_currency, t.sent_currency)   # sent units per 1 received unit
    if not mid:
        return TransferCost(None, round(your_rate, 4), None, t.received_amount, None, t.fees, None, None, None)
    ideal = t.sent_amount / mid
    hidden = ideal - t.received_amount
    fees_recv = (t.fees or 0) / mid
    total = hidden + fees_recv
    return TransferCost(
        market_rate=round(mid, 4), your_rate=round(your_rate, 4),
        should_have_received=round(ideal, 2), received=t.received_amount,
        hidden_cost_received=round(hidden, 2), fees_sent=t.fees or 0,
        fees_in_received=round(fees_recv, 2), total_cost_received=round(total, 2),
        total_cost_percent=round(100 * total / ideal, 2) if ideal else None,
    )
