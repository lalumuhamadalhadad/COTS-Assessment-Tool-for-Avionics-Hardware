"""Mock adapter for testing the pipeline WITHOUT any API (never report its numbers).

It copies the ground truth and injects controlled errors (wrong value, miss,
hallucination, wrong page, invalid JSON) with a seeded RNG, so score.py and
report.py can be checked end to end.
"""
from __future__ import annotations

import json
import random
import time
from pathlib import Path

from ..fields import FIELDS
from ..schema import empty_result

from .base import AdapterResult, parse_and_validate


class MockAdapter:
    input_mode = "pdf_native"

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.model_id = cfg.get("model_id", "mock")
        self.error_rate = cfg.get("error_rate", 0.15)
        self.calls = 0

    def extract(self, pdf_path: Path) -> AdapterResult:
        self.calls += 1
        rng = random.Random(f"{self.cfg.get('name', 'mock')}-{Path(pdf_path).stem}-{self.calls}")
        res = AdapterResult(n_calls=1, tokens_in=1000, tokens_out=400)
        t0 = time.perf_counter()
        gt_path = Path(self.cfg.get("ground_truth_dir", "ground_truth")) / f"{Path(pdf_path).stem}.json"
        gt = json.loads(gt_path.read_text(encoding="utf-8"))["fields"]
        if rng.random() < self.cfg.get("invalid_json_rate", 0.0):
            raw = '{"component_name": "broken", "supply_voltage": {"value": '
        else:
            out = empty_result()
            for f in FIELDS:
                g = gt.get(f.name) or {}
                if g.get("value") is not None:
                    out[f.name] = {"value": g["value"], "unit": g.get("unit"),
                                   "page": (g.get("pages") or [None])[0], "evidence": g.get("evidence")}
                r = rng.random()
                if r < self.error_rate / 3 and g.get("value") is not None:
                    out[f.name] = {"value": None, "unit": None, "page": None, "evidence": None}
                elif r < 2 * self.error_rate / 3 and g.get("value") is None:
                    out[f.name] = {"value": "42", "unit": "V", "page": 1, "evidence": "made up"}
                elif r < self.error_rate and g.get("value") is not None and f.ftype in ("number", "integer"):
                    out[f.name]["value"] = str(float(g["value"]) * 2)
                elif r < self.error_rate * 1.3 and g.get("value") is not None:
                    out[f.name]["page"] = (out[f.name]["page"] or 1) + 1
            raw = json.dumps(out)
        res.latency_s = time.perf_counter() - t0 + rng.uniform(1, 3)
        res.raw_outputs.append(raw)
        res.parsed, res.json_valid, res.schema_valid, res.error = parse_and_validate(raw)
        return res
