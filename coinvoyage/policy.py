"""Company mode: checks employee expense claims against a written policy.

The rules live in a YAML file (see policies/example_company.yaml), so a
finance team can change limits without changing code. Clear-cut rules are
checked by code. The AI is only used to read receipts and to judge fuzzy
cases, and anything unclear goes to a person instead of being guessed.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Optional

import yaml

POLICY_DIR = Path(__file__).parent / "policies"


def load_policy(name_or_path: str = "example_company") -> dict:
    p = Path(name_or_path)
    if not p.exists():
        p = POLICY_DIR / f"{name_or_path}.yaml"
    with open(p, encoding="utf-8") as f:
        return yaml.safe_load(f)


@dataclass
class Claim:
    employee: str
    date: date
    merchant: str
    amount: float
    category: str
    description: str = ""
    has_receipt: bool = True


@dataclass
class Decision:
    decision: str                       # approve, reject or escalate
    reasons: list[str] = field(default_factory=list)


def check_claim(claim: Claim, policy: dict, today: Optional[date] = None) -> Decision:
    today = today or date.today()
    reject, escalate = [], []
    text = f"{claim.merchant} {claim.description}".lower()

    for word in policy.get("not_allowed", []):
        if word.lower() in text:
            reject.append(f"'{word}' is not claimable under the policy")

    limit = (policy.get("limits") or {}).get(claim.category)
    if limit is not None and claim.amount > limit:
        reject.append(f"{claim.category} limit is {limit:.2f}, claim is {claim.amount:.2f}")

    need_receipt = policy.get("receipt_required_over")
    if need_receipt is not None and claim.amount > need_receipt and not claim.has_receipt:
        reject.append(f"A receipt is needed for claims over {need_receipt:.2f}")

    within = policy.get("submit_within_days")
    if within is not None and (today - claim.date).days > within:
        reject.append(f"Submitted more than {within} days after the expense")

    big = policy.get("manager_approval_over")
    if big is not None and claim.amount > big:
        escalate.append(f"Over {big:.2f}, so a manager must approve it")

    if policy.get("weekend_needs_reason") and claim.date.weekday() >= 5 and not claim.description.strip():
        escalate.append("Weekend expense with no reason given")

    if reject:
        return Decision("reject", reject + escalate)
    if escalate:
        return Decision("escalate", escalate)
    return Decision("approve", ["Within policy"])
