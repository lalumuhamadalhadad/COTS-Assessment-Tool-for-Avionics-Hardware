"""Draft catalog record from an extraction run (M2 step 2).

Every one of the 20 extraction fields and 5 review fields starts as `pending`; the model value
is kept in `model` and copied to `final` so the reviewer can confirm or correct it.
A manual-fill run (no valid output after the re-extraction) gives empty fields.
"""
from __future__ import annotations

from pathlib import Path

from core.extraction.batch import DocumentMeta, ExtractionRun
from core.extraction.fields import FIELD_NAMES, REVIEW_FIELD_NAMES
from core.extraction.schema import FieldValue
from core.io import save_model
from core.paths import dir_for, load_config

from .models import REF_RE, CatalogRecord, Document, ExtractionInfo, FieldReview, FinalValue, ReviewInfo


class DraftExists(RuntimeError):
    pass


def _field_from_model(raw: dict | None) -> FieldReview:
    if not raw:
        return FieldReview()
    m = FieldValue.model_validate(raw)
    final = FinalValue(value=m.value, unit=m.unit, pages=[m.page] if m.page else [], evidence=m.evidence)
    return FieldReview(model=m, final=final)


def draft_from_run(run: ExtractionRun, meta: DocumentMeta) -> CatalogRecord:
    if run.component_id != meta.component_id:
        raise ValueError(f"run is for {run.component_id}, meta for {meta.component_id}")
    parsed = run.parsed or {}
    fields = {name: _field_from_model(parsed.get(name)) for name in FIELD_NAMES}
    review_fields = {name: FieldReview() for name in REVIEW_FIELD_NAMES}
    return CatalogRecord(
        component_id=meta.component_id, version=1, component_type=meta.component_type,
        manufacturer=meta.manufacturer, product=meta.product,
        document=Document(file=f"{meta.component_id}.pdf", sha256=run.pdf_sha256, source_url=meta.source_url,
                          downloaded_on=meta.downloaded_on, source_type=meta.source_type),
        extraction=ExtractionInfo(run_id=run.run_id, model_id=run.model_id, model_version=run.model_version,
                                  prompt_version=run.prompt_version, attempts=len(run.attempts),
                                  schema_valid=run.schema_valid, manual_fill=run.manual_fill,
                                  latency_s=run.latency_s, tokens_in=run.tokens_in, tokens_out=run.tokens_out,
                                  cost_usd=run.cost_usd),
        fields=fields, review_fields=review_fields, functions=[], review=ReviewInfo(),
    )


def draft_path(component_id: str, cfg: dict | None = None) -> Path:
    return dir_for("catalog", cfg) / f"{component_id}.draft.json"


def approved_paths(component_id: str, cfg: dict | None = None) -> list[Path]:
    """Approved versions of one component, oldest first (numeric order: @v10 after @v2)."""
    out = []
    for p in dir_for("catalog", cfg).glob(f"{component_id}@v*.json"):
        m = REF_RE.match(p.stem)
        if m and m.group(1) == component_id:
            out.append((int(m.group(2)), p))
    return [p for _, p in sorted(out)]


def existing_record(component_id: str, cfg: dict | None = None) -> Path | None:
    """Approved record or draft for this component, if any (checked BEFORE calling the API)."""
    approved = approved_paths(component_id, cfg)
    if approved:
        return approved[-1]
    d = draft_path(component_id, cfg)
    return d if d.exists() else None


def save_draft(record: CatalogRecord, cfg: dict | None = None, overwrite: bool = False) -> Path:
    cfg = cfg or load_config()
    if record.review.approved:
        raise ValueError("save_draft is for drafts; approved records are written by the review step")
    if approved_paths(record.component_id, cfg):
        raise DraftExists(f"{record.component_id} already has an approved record (a new version is a separate step)")
    path = draft_path(record.component_id, cfg)
    if path.exists() and not overwrite:
        raise DraftExists(f"{path.name} exists (it may hold review progress); not overwritten")
    return save_model(record, path)
