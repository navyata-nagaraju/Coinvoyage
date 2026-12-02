"""Prompts are kept as plain text files with a version number in the name.

Keeping old versions lets the evaluation compare v1 against v2 and show,
with numbers, whether a prompt change helped.
"""
from pathlib import Path

PROMPT_DIR = Path(__file__).parent
DEFAULT_VERSIONS = {"extract": "v2", "categorise": "v1", "agent": "v1"}


def load_prompt(name: str, version: str | None = None) -> str:
    version = version or DEFAULT_VERSIONS.get(name, "v1")
    return (PROMPT_DIR / f"{name}_{version}.txt").read_text(encoding="utf-8")
