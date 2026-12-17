"""Shared adapter plumbing: result container, JSON/schema validation, chunk merge, retries."""
from __future__ import annotations

import json
import random
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from pydantic import ValidationError

from ..fields import FIELD_NAMES
from ..schema import ExtractionResult, empty_result


@dataclass
class AdapterResult:
    raw_outputs: list[str] = field(default_factory=list)
    parsed: dict | None = None
    json_valid: bool = False
    schema_valid: bool = False
    error: str | None = None
    latency_s: float = 0.0
    n_calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    tokens_thought: int = 0
    retries: int = 0
    extra: dict = field(default_factory=dict)


def parse_and_validate(raw: str) -> tuple[dict | None, bool, bool, str | None]:
    """Strict: no repair of broken JSON. Returns (data, json_ok, schema_ok, error)."""
    if raw is None:
        return None, False, False, "empty response"
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        return None, False, False, f"invalid JSON: {e}"
    try:
        obj = ExtractionResult.model_validate(data)
    except ValidationError as e:
        return None, True, False, f"schema violation: {str(e)[:500]}"
    return obj.model_dump(), True, True, None


def merge_chunks(parts: list[dict]) -> dict:
    """Merge chunk results: for each field take the first non-null value in page order."""
    out = empty_result()
    for p in parts:
        if out["component_name"] is None and p.get("component_name"):
            out["component_name"] = p["component_name"]
        for name in FIELD_NAMES:
            if out[name]["value"] in (None, "") and p[name]["value"] not in (None, ""):
                out[name] = p[name]
    return out


def is_transient(exc: Exception) -> bool:
    msg = str(exc).lower()
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if code in (408, 429, 500, 502, 503, 504):
        return True
    return any(s in msg for s in ("429", "rate limit", "resource_exhausted", "unavailable",
                                  "timeout", "timed out", "connection", "overloaded", "503", "502"))


def call_with_retry(fn: Callable[[], Any], max_retries: int = 4, base_delay: float = 5.0):
    """Retry only transient API errors (rate limit, 5xx, network). Returns (result, n_retries)."""
    attempt = 0
    while True:
        try:
            return fn(), attempt
        except Exception as e:  # noqa: BLE001
            if attempt >= max_retries or not is_transient(e):
                raise
            delay = base_delay * (2 ** attempt) + random.uniform(0, 1)
            print(f"    transient error ({type(e).__name__}: {str(e)[:120]}), retry in {delay:.0f}s")
            time.sleep(delay)
            attempt += 1


class heartbeat:
    """Print a dot every `every` seconds while waiting for a slow model call, so the window never looks frozen."""

    def __init__(self, every: float = 30.0):
        import threading
        self.every, self._stop = every, threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        while not self._stop.wait(self.every):
            print(".", end="", flush=True)

    def __enter__(self):
        self._t.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        return False


def get_adapter(cfg: dict):
    kind = cfg["adapter"]
    if kind == "gemini":
        from .gemini import GeminiAdapter
        return GeminiAdapter(cfg)
    if kind == "mock":
        from .mock import MockAdapter
        return MockAdapter(cfg)
    raise ValueError(f"unknown adapter {kind!r}")
