"""Phase A extraction service: ONE path used by the CLI and by the Streamlit Extract page.

extract_document():
  - production settings from config.json (gemini-3.8-flash, T=0, seed 42, JSON schema, prompt v1.2)
  - refuses to run if config prompt_version != prompt.PROMPT_VERSION (frozen v1.2)
  - attempt 1; if the output is not schema-valid, ONE re-extraction; if still invalid -> manual_fill
  - writes the raw run once to <extractions>/<run_id>.json (exclusive create, never overwritten)
  - the mock adapter is refused unless the data root is a sandbox (AVIONICS_DATA_ROOT)
  - with project data: the synthetic sandbox sample and ids containing 'mock' are refused

CLI (from avionics_tool/):
  python -m core.extraction.batch --meta meta.json            # one document (meta = object)
  python -m core.extraction.batch --meta metas.json --all     # list of metas; skips ids with a draft/record
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from core.catalog.models import COMPONENT_ID_RE, ComponentType
from core.hashing import sha256_file
from core.io import dump_json_text, load_json
from core.paths import dir_for, extraction_cfg, is_sandbox, load_config

from .adapters import get_adapter
from .prompt import PROMPT_VERSION


class PromptVersionMismatch(RuntimeError):
    pass


class MockNotAllowed(RuntimeError):
    pass


class DocumentMeta(BaseModel):
    """What the user enters for a datasheet (Extract page form / CLI meta file)."""
    model_config = ConfigDict(extra="forbid")

    component_id: str = Field(pattern=COMPONENT_ID_RE)
    component_type: ComponentType
    manufacturer: str = Field(min_length=1)
    product: str = Field(min_length=1)
    source_url: Optional[str] = None
    downloaded_on: Optional[dt.date] = None
    source_type: str = Field("native_pdf", pattern=r"^(native_pdf|scanned_pdf|web_print)$")


@dataclass
class ExtractionRun:
    run_id: str
    component_id: str
    pdf_file: str
    pdf_sha256: str
    adapter: str
    model_id: str
    prompt_version: str
    input_mode: str
    settings: dict
    started_at: str
    finished_at: str
    attempts: list = field(default_factory=list)
    schema_valid: bool = False
    manual_fill: bool = False
    parsed: Optional[dict] = None
    model_version: Optional[str] = None
    latency_s: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    tokens_thought: int = 0
    cost_usd: float = 0.0
    run_file: Optional[str] = None

    def to_dict(self) -> dict:
        return asdict(self)


def _utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def cost_usd(tokens_in: int, tokens_out: int, tokens_thought: int, ex: dict) -> float:
    """Price per 1M tokens from config.json. Thinking tokens are billed as output tokens."""
    return round(tokens_in * ex.get("price_in_per_1m_usd", 0.0) / 1e6
                 + (tokens_out + tokens_thought) * ex.get("price_out_per_1m_usd", 0.0) / 1e6, 6)


def extract_document(pdf_path: str | Path, meta: DocumentMeta, cfg: dict | None = None,
                     adapter=None, now: dt.datetime | None = None) -> ExtractionRun:
    cfg = cfg or load_config()
    ex = extraction_cfg(cfg)
    if ex.get("prompt_version") != PROMPT_VERSION:
        raise PromptVersionMismatch(f"config prompt_version {ex.get('prompt_version')!r} != frozen {PROMPT_VERSION!r}")
    if ex.get("adapter") == "mock" and not is_sandbox():
        raise MockNotAllowed("mock adapter only with a sandbox data root (set AVIONICS_DATA_ROOT)")
    pdf_path = Path(pdf_path)
    from .intake import guard_real_mode
    guard_real_mode(meta.component_id, sha256_file(pdf_path))
    adapter = adapter or get_adapter(ex)
    started = now or _utc_now()
    run_id = f"{started.strftime('%Y-%m-%dT%H-%M-%SZ')}_{meta.component_id}"

    max_attempts = 1 + int(ex.get("max_reextractions", 1))
    attempts, last = [], None
    for n in range(1, max_attempts + 1):
        res = adapter.extract(pdf_path)
        last = res
        attempts.append({"attempt": n, **asdict(res)})
        if res.schema_valid:
            break

    tot = {k: sum(a[k] for a in attempts) for k in ("latency_s", "tokens_in", "tokens_out", "tokens_thought")}
    run = ExtractionRun(
        run_id=run_id, component_id=meta.component_id, pdf_file=pdf_path.name, pdf_sha256=sha256_file(pdf_path),
        adapter=ex.get("adapter"), model_id=getattr(adapter, "model_id", ex.get("model_id")),
        prompt_version=PROMPT_VERSION, input_mode=getattr(adapter, "input_mode", "pdf_native"),
        settings={k: ex.get(k) for k in ("temperature", "seed", "schema_mode", "thinking", "max_reextractions")},
        started_at=started.isoformat(), finished_at=(now or _utc_now()).isoformat(),
        attempts=attempts, schema_valid=bool(last and last.schema_valid),
        manual_fill=not (last and last.schema_valid),
        parsed=last.parsed if (last and last.schema_valid) else None,
        model_version=(last.extra or {}).get("model_version") if last else None,
        latency_s=round(tot["latency_s"], 3), tokens_in=tot["tokens_in"], tokens_out=tot["tokens_out"],
        tokens_thought=tot["tokens_thought"],
        cost_usd=cost_usd(tot["tokens_in"], tot["tokens_out"], tot["tokens_thought"], ex),
    )
    out = dir_for("extractions", cfg) / f"{run_id}.json"
    run.run_file = out.name
    with out.open("x", encoding="utf-8", newline="\n") as fh:
        fh.write(dump_json_text(run.to_dict()))
    return run


def load_run(path: str | Path) -> ExtractionRun:
    return ExtractionRun(**load_json(path))


def _main(argv=None) -> int:
    from core.catalog.drafts import DraftExists, draft_from_run, existing_record, save_draft

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--meta", required=True, help="JSON file: one DocumentMeta object, or a list with --all")
    ap.add_argument("--all", action="store_true", help="process every meta in the list; skip ids with a draft/record")
    args = ap.parse_args(argv)
    cfg = load_config()
    raw = load_json(args.meta)
    metas = [DocumentMeta.model_validate(m) for m in (raw if isinstance(raw, list) else [raw])]
    if len(metas) > 1 and not args.all:
        ap.error("meta file holds a list: add --all")
    ds_dir = dir_for("datasheets", cfg)
    for meta in metas:
        pdf = ds_dir / f"{meta.component_id}.pdf"
        if not pdf.exists():
            print(f"SKIP {meta.component_id}: {pdf} not found")
            continue
        found = existing_record(meta.component_id, cfg)
        if found:
            print(f"SKIP {meta.component_id}: {found.name} exists")
            continue
        try:
            run = extract_document(pdf, meta, cfg)
            path = save_draft(draft_from_run(run, meta), cfg)
        except DraftExists as e:
            print(f"SKIP {meta.component_id}: {e}")
            continue
        print(f"{meta.component_id}: attempts={len(run.attempts)} valid={run.schema_valid} manual_fill={run.manual_fill} "
              f"latency={run.latency_s:.1f}s cost=${run.cost_usd:.4f} -> {path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(_main())
