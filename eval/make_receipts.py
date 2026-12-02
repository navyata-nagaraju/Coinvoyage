"""Creates a test set of made-up receipt images with the correct answers.

Each image is drawn with Pillow and saved next to a JSON file holding the
true shop, date, currency and total. Some receipts are made harder on
purpose: a subtotal that differs from the total, a discount line, a faded
print, a tilted photo, or an Indian-format date. Run:

    python eval/make_receipts.py
"""
from __future__ import annotations

import json
import random
from datetime import date, timedelta
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = Path(__file__).parent / "data" / "receipts"

UK = [("ALDI STORES", ["Milk 2L", "Bread", "Eggs x12", "Basmati rice 5kg", "Onions", "Bananas", "Chicken breast"]),
      ("Sainsbury's", ["Tomatoes", "Yoghurt", "Coriander", "Pasta", "Olive oil", "Apples"]),
      ("TESCO EXPRESS", ["Meal deal", "Crisps", "Water 1.5L", "Chocolate"]),
      ("Boots", ["Moisturiser", "Shampoo", "Toothpaste", "Lip balm"]),
      ("Primark", ["Scarf", "Thermal top", "Socks 5pk", "Gloves"]),
      ("Poundland", ["Storage box", "Dish soap", "Sponges", "Bin bags"]),
      ("Costa Coffee", ["Flat white", "Croissant", "Latte"]),
      ("WHSmith", ["Notebook A4", "Pens x10", "Highlighters"]),
      ("Superdrug", ["Face wash", "Deodorant", "Cotton pads"]),
      ("Wilko", ["Hangers x10", "Cereal container", "Laundry basket"])]
INDIA = [("Croma Electronics", ["Power bank", "USB-C cable", "Adaptor"]),
         ("Westside", ["Kurta", "Lounge pants"]),
         ("DMart", ["Toor dal 1kg", "Atta 5kg", "Spices pack", "Ghee 500ml"]),
         ("Apollo Pharmacy", ["Paracetamol", "Vitamin D", "Cough syrup"])]


def font(size: int):
    for name in ("DejaVuSansMono.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def draw_receipt(lines: list[str], hard: str, rnd: random.Random) -> Image.Image:
    f = font(22)
    h = 60 + 34 * len(lines)
    img = Image.new("RGB", (560, h), (252, 251, 247))
    d = ImageDraw.Draw(img)
    y = 30
    for line in lines:
        colour = (40, 40, 40) if hard != "faded" else (150, 150, 150)
        d.text((30, y), line, fill=colour, font=f)
        y += 34
    if hard == "tilted":
        img = img.rotate(rnd.uniform(-6, 6), expand=True, fillcolor=(90, 90, 90))
    if hard == "blurry":
        img = img.filter(ImageFilter.GaussianBlur(1.4))
    return img


def make(n: int = 40, seed: int = 11) -> None:
    rnd = random.Random(seed)
    OUT.mkdir(parents=True, exist_ok=True)
    hard_modes = ["none"] * 5 + ["subtotal", "discount", "faded", "tilted", "blurry", "indian_date"]
    for i in range(n):
        india = i % 6 == 5
        shop, pool = rnd.choice(INDIA if india else UK)
        cur, sym = ("INR", "Rs") if india else ("GBP", "£")
        day = date(2026, 8, 1) + timedelta(days=rnd.randint(0, 120))
        items = [(name, round(rnd.uniform(40, 2500) if india else rnd.uniform(0.5, 9.5), 2))
                 for name in rnd.sample(pool, k=min(len(pool), rnd.randint(2, 5)))]
        sub = round(sum(a for _, a in items), 2)
        hard = rnd.choice(hard_modes)
        total = sub
        lines = [shop.upper(), "Exeter, EX4 4QJ" if not india else "Bengaluru 560001", "-" * 32]
        lines += [f"{n_[:20]:<20}{sym}{a:>9.2f}" for n_, a in items]
        lines.append("-" * 32)
        if hard in ("subtotal", "discount"):
            disc = round(sub * 0.1, 2)
            lines.append(f"{'SUBTOTAL':<20}{sym}{sub:>9.2f}")
            lines.append(f"{'Student discount' if hard == 'discount' else 'Offer saving':<20}-{sym}{disc:>8.2f}")
            total = round(sub - disc, 2)
        lines.append(f"{'TOTAL':<20}{sym}{total:>9.2f}")
        lines.append("Paid by card" if not india else "Paid by UPI")
        ds = day.strftime("%d/%m/%Y") if hard != "indian_date" else day.strftime("%d-%m-%y")
        lines.append(f"{ds}  {rnd.randint(8, 21):02d}:{rnd.randint(0, 59):02d}")
        if not india:
            lines.append(f"VAT number GB {rnd.randint(100000000, 999999999)}")
        img = draw_receipt(lines, hard, rnd)
        stem = f"r{i + 1:02d}_{hard}"
        img.save(OUT / f"{stem}.png")
        (OUT / f"{stem}.json").write_text(json.dumps({
            "doc_type": "receipt", "merchant": shop, "date": day.isoformat(), "currency": cur,
            "total": total, "hard": hard}, indent=1))

    # Two payment schedules and two transfer receipts, so every route is tested.
    sched = [("Student Homes Ltd tenancy schedule", "GBP", [("Rent instalment 1", "2026-09-05", 925.0),
             ("Rent instalment 2", "2026-10-01", 2775.0), ("Rent instalment 3", "2027-01-08", 3700.0),
             ("Rent instalment 4", "2027-04-09", 2035.0)]),
             ("Fee letter: tuition instalments", "GBP", [("Tuition instalment 1", "2026-09-15", 8900.0),
              ("Tuition instalment 2", "2027-01-15", 8900.0)])]
    for k, (title, cur, rows) in enumerate(sched):
        lines = [title, "-" * 40] + [f"{t:<24}{d:<12}£{a:>8.2f}" for t, d, a in rows]
        draw_receipt(lines, "none", rnd).save(OUT / f"s{k + 1:02d}_schedule.png")
        (OUT / f"s{k + 1:02d}_schedule.json").write_text(json.dumps({
            "doc_type": "payment_schedule", "currency": cur,
            "instalments": [{"title": t, "due_date": d, "amount": a} for t, d, a in rows]}, indent=1))
    for k, (sent, recv, fee, day) in enumerate([(1000000, 7781.50, 990, "2026-07-24"), (500000, 3958.00, 0, "2026-09-22")]):
        lines = ["OUTWARD REMITTANCE ADVICE", "-" * 36, f"Date: {day}", f"Debit amount: INR {sent:,.2f}",
                 f"Credit amount: GBP {recv:,.2f}", f"Charges: INR {fee:,.2f}", "Beneficiary: Own account, UK"]
        draw_receipt(lines, "none", rnd).save(OUT / f"t{k + 1:02d}_transfer.png")
        (OUT / f"t{k + 1:02d}_transfer.json").write_text(json.dumps({
            "doc_type": "transfer", "date": day, "transfer": {"sent_amount": sent, "sent_currency": "INR",
            "received_amount": recv, "received_currency": "GBP", "fees": fee}}, indent=1))
    print(f"Wrote {n} receipts, 2 schedules and 2 transfers to {OUT}")


if __name__ == "__main__":
    make()
