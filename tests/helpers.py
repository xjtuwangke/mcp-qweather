#!/usr/bin/env python3
"""Shared test helpers for MCP Weather.

Two layers:

* **unit** — pure functions (validators, response normalizers, config). These
  never touch the network and run in CI with ``uv run pytest -m "not integration"``.
* **integration** — drives the real MCP server against the live QWeather API.
  They consume API quota, so they are opt-in: ``uv run pytest -m integration``.
"""

import json
from dataclasses import dataclass


@dataclass
class TestResult:
    name: str
    passed: bool
    message: str = ""

    def __str__(self) -> str:
        status = "PASS" if self.passed else "FAIL"
        msg = f"[{status}] {self.name}"
        if self.message:
            msg += f" - {self.message}"
        return msg


def result_data(result) -> dict:
    """Return a tool result as a plain dict.

    When a tool declares an ``output_schema`` the client may hand back a
    structured model (``Root``) rather than a dict, so normalize here instead of
    making every test care.
    """
    structured = getattr(result, "structured_content", None)
    if isinstance(structured, dict):
        return structured
    data = result.data
    if isinstance(data, dict):
        return data
    content = getattr(result, "content", None) or []
    if content and getattr(content[0], "text", None):
        try:
            return json.loads(content[0].text)
        except json.JSONDecodeError:
            pass
    if hasattr(data, "model_dump"):
        return data.model_dump()
    return dict(data)
