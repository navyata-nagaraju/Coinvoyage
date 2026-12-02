"""Measures how well Coinvoyage works, with numbers.

    python eval/run_eval.py categorise            # no API key needed
    python eval/run_eval.py extract --prompt v1   # needs GEMINI_API_KEY
    python eval/run_eval.py extract --prompt v2
    python eval/run_eval.py chat                  # needs GEMINI_API_KEY

Each run saves its scores to eval/results/ and adds a line to eval/results/REPORT.md,
so you can compare prompt versions over time.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from datetime import date, datetime
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

from coinvoyage.agent import Agent  # noqa: E402
from coinvoyage.categorise import Categoriser  # noqa: E402
from coinvoyage.config import load_template  # noqa: E402
from coinvoyage.fx import FX  # noqa: E402
from coinvoyage.ledger import Ledger  # noqa: E402
from coinvoyage.llm import get_llm  # noqa: E402
from coinvoyage.prompts import load_prompt  # noqa: E402
from coinvoyage.store import Store  # noqa: E402

DATA = Path(__file__).parent / "data"
RESULTS = Path(__file__).parent / "results"


def save(task: str, label: str, scores: dict, details: list) -> None:
    RESULTS.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    (RESULTS / f"{task}_{label}.json").write_text(json.dumps({"run": stamp, "scores": scores, "details": details},
                                                             indent=1, default=str))
    report = RESULTS / "REPORT.md"
    if not report.exists():
        report.write_text("# Evaluation results\n\n| When | Task | Version | Scores |\n|---|---|---|---|\n")
    with report.open("a") as f:
        f.write(f"| {stamp} | {task} | {label} | " + ", ".join(f"{k}: {v}" for k, v in scores.items()) + " |\n")
    print(json.dumps(scores, indent=1))


def eval_categorise(use_ai: bool, label: str = "") -> None:
    rows = list(csv.DictReader(open(DATA / "categories.csv")))
    llm = get_llm() if use_ai else None
    c = Categoriser(load_template("international_student"), {}, llm)
    right, decided, details = 0, 0, []
    for r in rows:
        g = c.guess(r["description"])
        ok = g.category == r["expected"]
        right += ok
        decided += g.method != "none"
        details.append({**r, "got": g.category, "method": g.method, "ok": ok})
    n = len(rows)
    save("categorise", label or ("rules+ai" if llm else "rules"), {
        "examples": n, "accuracy": f"{100 * right / n:.0f}%",
        "decided_without_asking": f"{100 * decided / n:.0f}%"}, details)
    for d in details:
        if not d["ok"]:
            print(f"  wrong: {d['description']!r} expected {d['expected']}, got {d['got']} ({d['method']})")


def _close(a: str, b: str) -> bool:
    a, b = (a or "").lower().replace("'", ""), (b or "").lower().replace("'", "")
    return a in b or b in a or SequenceMatcher(None, a, b).ratio() > 0.8


def eval_extract(version: str) -> None:
    llm = get_llm()
    if llm is None:
        sys.exit("Set GEMINI_API_KEY in .env first.")
    prompt = load_prompt("extract", version)
    files = sorted((DATA / "receipts").glob("*.png"))
    counts = {"type": 0, "merchant": 0, "date": 0, "currency": 0, "total": 0, "all_fields": 0}
    receipts, details, started = 0, [], time.time()
    for img in files:
        truth = json.loads(img.with_suffix(".json").read_text())
        try:
            got = llm.read_document(prompt, img.read_bytes(), "image/png") or {}
        except Exception as e:
            got = {"error": str(e)}
        ok_type = got.get("doc_type") == truth["doc_type"]
        counts["type"] += ok_type
        row = {"file": img.name, "truth": truth, "got": got, "type_ok": ok_type}
        if truth["doc_type"] == "receipt":
            receipts += 1
            checks = {
                "merchant": _close(got.get("merchant"), truth["merchant"]),
                "date": str(got.get("date"))[:10] == truth["date"],
                "currency": str(got.get("currency")).upper() == truth["currency"],
                "total": got.get("total") is not None and abs(float(got["total"]) - truth["total"]) < 0.011,
            }
            for k, v in checks.items():
                counts[k] += v
            counts["all_fields"] += all(checks.values())
            row.update(checks)
        details.append(row)
        time.sleep(1)     # stay inside the free tier's rate limit
    n = len(files)
    pct = lambda k, d: f"{100 * counts[k] / d:.0f}%"  # noqa: E731
    save("extract", version, {"documents": n, "doc_type": pct("type", n), "merchant": pct("merchant", receipts),
                              "date": pct("date", receipts), "currency": pct("currency", receipts),
                              "total": pct("total", receipts), "all_fields_right": pct("all_fields", receipts),
                              "seconds_per_doc": round((time.time() - started) / n, 1)}, details)


def eval_chat() -> None:
    llm = get_llm()
    if llm is None:
        sys.exit("Set GEMINI_API_KEY in .env first.")
    right, details = 0, []
    cases = [json.loads(line) for line in open(DATA / "chat.jsonl")]
    for case in cases:
        store = Store(":memory:")
        ledger = Ledger(store, FX(store, lambda d, b, q: {("INR", "GBP"): 1 / 125.5}.get((b, q), None)), llm)
        ledger.setup("international_student")
        ledger.add_instalment("Rent instalment 3", date(2027, 1, 8), 3700, "GBP", "Rent")
        ledger.add_debt("Sam", 15, "they_owe")
        out = Agent(ledger, llm).chat(case["message"], today=date(2026, 12, 2))
        tools = sorted(s["tool"] for s in out.trace)
        ok = tools == sorted(case["tools"])
        if ok and case.get("debt"):
            debt_calls = [s["args"] for s in out.trace if s["tool"] == "record_debt"]
            ok = any(a.get("person", "").lower() == case["debt"]["person"].lower()
                     and abs(float(a.get("amount", 0)) - case["debt"]["amount"]) < 0.01
                     and a.get("direction") == case["debt"]["direction"] for a in debt_calls)
        right += ok
        details.append({"message": case["message"], "expected": case["tools"], "got": tools, "reply": out.reply, "ok": ok})
        time.sleep(1)
    save("chat", "agent_v1", {"messages": len(cases), "right_tools": f"{100 * right / len(cases):.0f}%"}, details)


if __name__ == "__main__":
    load_dotenv(ROOT / ".env")
    p = argparse.ArgumentParser()
    p.add_argument("task", choices=["categorise", "extract", "chat"])
    p.add_argument("--prompt", default="v2")
    p.add_argument("--label", default="")
    p.add_argument("--ai", action="store_true", help="categorise: let the AI decide unknown shops")
    a = p.parse_args()
    {"categorise": lambda: eval_categorise(a.ai, a.label), "extract": lambda: eval_extract(a.prompt), "chat": eval_chat}[a.task]()
