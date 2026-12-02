"""Decides which category an expense belongs to.

It tries three things in order, from cheapest to most expensive:
  1. Rules learned from the user's own corrections ("Boots is Health for me").
  2. Shop-name keywords from the template files (free and instant).
  3. The AI model, only when the first two cannot decide.
If nothing works, the expense goes to the review list for the user to check.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from .config import Template


def merchant_key(text: str) -> str:
    """Turn a messy shop name into a simple key.

    "Sainsbury's (chicken, onion)" -> "sainsburys"
    "ALDI " -> "aldi"
    """
    text = re.sub(r"\(.*?\)", " ", text or "")          # drop notes in brackets
    text = re.sub(r"[^a-z0-9 &]", "", text.lower())       # keep letters, digits, spaces, &
    words = text.split()
    return " ".join(words[:2]) if words else ""


@dataclass
class CategoryGuess:
    category: str
    confidence: float     # 0 to 1
    method: str           # learned, keyword, ai, none


class Categoriser:
    def __init__(self, template: Template, learned: Optional[dict[str, str]] = None, llm=None):
        self.template = template
        self.learned = learned or {}
        self.llm = llm
        # Pre-build one regular expression per keyword so matching is fast.
        self._patterns: list[tuple[re.Pattern, str, int]] = []
        for category, words in template.keywords.items():
            for w in words:
                w = str(w).lower()
                left = r"\b" if w[:1].isalnum() else ""
                # Words of 4+ letters may be followed by more letters, so "nando" matches
                # "NANDOS" and "sainsbury" matches "SAINSBURYS". Short words must match whole.
                right = r"\b" if (w[-1:].isalnum() and len(w.strip()) < 4) else ""
                self._patterns.append((re.compile(left + re.escape(w.strip()) + right), category, len(w)))

    def keyword_match(self, text: str) -> Optional[str]:
        """Return the category of the longest keyword found in the text."""
        text = (text or "").lower()
        best, best_len = None, 0
        for pattern, category, length in self._patterns:
            if length > best_len and pattern.search(text):
                best, best_len = category, length
        return best

    def guess(self, merchant: str, description: str = "", items: Optional[list] = None) -> CategoryGuess:
        key = merchant_key(merchant)
        if key and key in self.learned:
            return CategoryGuess(self.learned[key], 1.0, "learned")

        # The shop name is the strongest clue, so check it on its own first.
        cat = self.keyword_match(merchant.split("(")[0]) if merchant else None
        if cat:
            return CategoryGuess(cat, 0.9, "keyword")
        extra = " ".join([merchant or "", description or ""] + [str(i.get("name", i)) if isinstance(i, dict) else str(i)
                                                               for i in (items or [])])
        cat = self.keyword_match(extra)
        if cat:
            return CategoryGuess(cat, 0.75, "keyword")

        if self.llm is not None:
            ai = self._ask_ai(merchant, description, items)
            if ai:
                return ai
        return CategoryGuess("Others", 0.0, "none")

    def _ask_ai(self, merchant, description, items) -> Optional[CategoryGuess]:
        from .prompts import load_prompt
        prompt = load_prompt("categorise").format(
            categories=", ".join(self.template.categories),
            merchant=merchant, description=description or "-",
            items=", ".join(str(i.get("name", i)) if isinstance(i, dict) else str(i) for i in (items or [])) or "-",
        )
        try:
            data = self.llm.generate_json(prompt)
        except Exception:
            return None
        cat = (data or {}).get("category")
        conf = float((data or {}).get("confidence", 0.5))
        if cat in self.template.categories:
            return CategoryGuess(cat, conf, "ai")
        return None
