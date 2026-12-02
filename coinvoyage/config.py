"""Loads templates: the starting setup a new user picks in about two minutes.

A template is a small YAML file. It lists the categories to show, default
monthly budgets, the two currencies and which shop-name files to use.
Anyone can add a new template without touching Python code.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

TEMPLATE_DIR = Path(__file__).parent / "templates"


def _load(name: str) -> dict:
    with open(TEMPLATE_DIR / name, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def all_categories() -> list[dict]:
    """Every standard category with its kind (everyday or one_off)."""
    return _load("categories.yaml")["categories"]


def category_kind(name: str) -> str:
    for c in all_categories():
        if c["name"] == name:
            return c["kind"]
    return "everyday"


def list_templates() -> list[dict]:
    """Templates the user can choose from on the setup page."""
    out = []
    for p in sorted(TEMPLATE_DIR.glob("*.yaml")):
        if p.name in ("categories.yaml",) or p.name.startswith("merchants_"):
            continue
        data = _load(p.name)
        out.append({"id": p.stem, "name": data.get("name", p.stem), "description": data.get("description", "")})
    return out


@dataclass
class Template:
    id: str
    name: str
    local_currency: str
    home_currency: str
    categories: list[str]
    budgets: dict[str, float]
    keywords: dict[str, list[str]] = field(default_factory=dict)


def load_template(template_id: str) -> Template:
    data = _load(f"{template_id}.yaml")
    keywords: dict[str, list[str]] = {}
    for mf in data.get("merchant_files", []):
        for cat, words in _load(mf).items():
            keywords.setdefault(cat, []).extend(words or [])
    return Template(
        id=template_id,
        name=data.get("name", template_id),
        local_currency=data.get("local_currency", "GBP"),
        home_currency=data.get("home_currency", data.get("local_currency", "GBP")),
        categories=data.get("categories", [c["name"] for c in all_categories()]),
        budgets=data.get("budgets", {}) or {},
        keywords=keywords,
    )
