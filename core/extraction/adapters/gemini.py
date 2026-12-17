"""Gemini API adapter (google-genai SDK). Sends the PDF natively (input_mode = pdf_native).

API key: environment variable GEMINI_API_KEY (or GOOGLE_API_KEY). Never put it in code.
PDFs <= ~20 MB are sent inline; larger files go through the Files API.
"""
from __future__ import annotations

import os
import time
from pathlib import Path

from ..prompt import SYSTEM_PROMPT, build_prompt
from ..schema import inline_schema

from .base import AdapterResult, call_with_retry, heartbeat, parse_and_validate

INLINE_LIMIT = 19 * 1024 * 1024


class GeminiAdapter:
    input_mode = "pdf_native"

    def __init__(self, cfg: dict):
        from google import genai
        key = os.environ.get(cfg.get("api_key_env", "GEMINI_API_KEY")) or os.environ.get("GOOGLE_API_KEY")
        if not key:
            raise RuntimeError("Set GEMINI_API_KEY (environment variable) before running the Gemini adapter.")
        self.cfg = cfg
        from google.genai import types
        self.client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=int(cfg.get("timeout_s", 600) * 1000)))
        self.model_id = cfg["model_id"]

    def _config(self):
        from google.genai import types
        kw = dict(system_instruction=SYSTEM_PROMPT, response_mime_type="application/json")
        if self.cfg.get("schema_mode", "json_schema") == "json_schema":
            kw["response_json_schema"] = inline_schema()
        if self.cfg.get("temperature") is not None:
            kw["temperature"] = self.cfg["temperature"]
        if self.cfg.get("seed") is not None:
            kw["seed"] = self.cfg["seed"]
        th = self.cfg.get("thinking")
        if th:
            kw["thinking_config"] = types.ThinkingConfig(**th)
        return types.GenerateContentConfig(**kw)

    def extract(self, pdf_path: Path) -> AdapterResult:
        from google.genai import types
        res = AdapterResult()
        data = Path(pdf_path).read_bytes()
        if len(data) <= INLINE_LIMIT:
            doc_part = types.Part.from_bytes(data=data, mime_type="application/pdf")
        else:
            doc_part = self.client.files.upload(file=str(pdf_path))
        contents = [doc_part, build_prompt(self.input_mode)]
        config = self._config()

        t0 = time.perf_counter()
        print("(waiting for Gemini; a dot every 30 s)", end=" ", flush=True)
        try:
            with heartbeat():
                resp, retries = call_with_retry(
                    lambda: self.client.models.generate_content(model=self.model_id, contents=contents, config=config),
                    max_retries=self.cfg.get("max_retries", 6), base_delay=self.cfg.get("retry_base_delay", 10))
        except Exception as e:  # noqa: BLE001
            res.latency_s = time.perf_counter() - t0
            res.error = f"API error: {type(e).__name__}: {str(e)[:500]}"
            return res
        res.latency_s = time.perf_counter() - t0
        res.retries = retries
        res.n_calls = 1

        um = getattr(resp, "usage_metadata", None)
        if um:
            res.tokens_in = um.prompt_token_count or 0
            res.tokens_out = um.candidates_token_count or 0
            res.tokens_thought = um.thoughts_token_count or 0
        try:
            res.extra["finish_reason"] = str(resp.candidates[0].finish_reason)
            res.extra["model_version"] = getattr(resp, "model_version", None)
        except Exception:  # noqa: BLE001
            pass

        raw = resp.text
        res.raw_outputs.append(raw or "")
        res.parsed, res.json_valid, res.schema_valid, res.error = parse_and_validate(raw)
        return res
