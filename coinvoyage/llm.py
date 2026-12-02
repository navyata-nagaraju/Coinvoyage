"""Talks to the AI model.

Coinvoyage uses Google's Gemini API because it has a free tier and can read
images and PDFs. The code calls the REST API directly with `requests`, so
there is no extra SDK to install and every step is easy to read.

Any class with the same three methods (generate_json, read_document,
chat_with_tools) can replace GeminiClient, for example a local model.
"""
from __future__ import annotations

import base64
import json
import os
import re
from typing import Any, Optional

import requests

API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def parse_json(text: str) -> Any:
    """Models sometimes wrap JSON in ``` fences. Strip them and parse."""
    text = (text or "").strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1)
    start = min([i for i in (text.find("{"), text.find("[")) if i >= 0], default=0)
    return json.loads(text[start:])


class GeminiClient:
    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None, timeout: int = 60):
        self.api_key = api_key or os.getenv("GEMINI_API_KEY", "")
        self.model = model or os.getenv("GEMINI_MODEL", "gemini-flash-latest")
        self.timeout = timeout
        if not self.api_key:
            raise RuntimeError("Set GEMINI_API_KEY in your .env file to use the AI features.")

    def _post(self, body: dict) -> dict:
        r = requests.post(API_URL.format(model=self.model), json=body, timeout=self.timeout,
                          headers={"x-goog-api-key": self.api_key})
        if not r.ok:
            raise RuntimeError(f"Gemini API error {r.status_code}: {r.text[:300]}")
        return r.json()

    @staticmethod
    def _parts(resp: dict) -> list[dict]:
        try:
            return resp["candidates"][0]["content"]["parts"]
        except (KeyError, IndexError):
            return []

    def generate_json(self, prompt: str, attachments: Optional[list[tuple[bytes, str]]] = None) -> Any:
        parts: list[dict] = [{"text": prompt}]
        for data, mime in attachments or []:
            parts.append({"inline_data": {"mime_type": mime, "data": base64.b64encode(data).decode()}})
        resp = self._post({"contents": [{"role": "user", "parts": parts}],
                           "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}})
        text = "".join(p.get("text", "") for p in self._parts(resp) if not p.get("thought"))
        return parse_json(text)

    def read_document(self, prompt: str, data: bytes, mime: str) -> Any:
        return self.generate_json(prompt, [(data, mime)])

    def chat_with_tools(self, system: str, contents: list[dict], tools: list[dict]) -> dict:
        """One step of a tool-using conversation.

        Returns the model's reply content: a dict with "role" and "parts".
        A part is either {"text": ...} or {"functionCall": {"name": ..., "args": {...}}}.
        """
        # The model's turns are sent back exactly as received, including any
        # thoughtSignature fields, which newer Gemini models require.
        resp = self._post({
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": contents,
            "tools": [{"functionDeclarations": tools}],
            "generationConfig": {"temperature": 0},
        })
        parts = self._parts(resp)
        return {"role": "model", "parts": parts or [{"text": ""}]}


class FakeLLM:
    """A pretend model for tests and offline demos.

    Give it a list of answers and it returns them in order, so tests can check
    the agent's logic without the internet or an API key.
    """

    def __init__(self, json_answers: Optional[list] = None, chat_steps: Optional[list[dict]] = None):
        self.json_answers = list(json_answers or [])
        self.chat_steps = list(chat_steps or [])
        self.calls: list = []

    def generate_json(self, prompt, attachments=None):
        self.calls.append(("json", prompt))
        return self.json_answers.pop(0) if self.json_answers else {}

    def read_document(self, prompt, data, mime):
        return self.generate_json(prompt, [(data, mime)])

    def chat_with_tools(self, system, contents, tools):
        self.calls.append(("chat", contents[-1]))
        if self.chat_steps:
            return self.chat_steps.pop(0)
        return {"role": "model", "parts": [{"text": "Done."}]}


def get_llm():
    """Return a Gemini client if a key is set, otherwise None (the app still works without AI)."""
    try:
        return GeminiClient()
    except RuntimeError:
        return None
