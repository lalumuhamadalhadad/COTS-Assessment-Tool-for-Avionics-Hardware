"""Catalog overview for the Catalog page (Tier 2): one row per component, summary numbers for the paper.

Reads data/catalog (non-recursive) and data/datasheets only. An approved record supersedes its draft.
Invalid files are reported, never silently skipped.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import ValidationError

from core.io import load_model
from core.paths import dir_for, load_config

from .models import CatalogRecord, ReviewStatus
from .review_ops import na_counts

STATUSES = [s.value for s in ReviewStatus]
NOTE_PREFIXES = ("HALLUCINATION:", "CONFLICT:", "VARIANT:", "OVERRIDE:",
                 "PORT-LIMIT:")


@dataclass
class CatalogOverview:
    rows: list[dict] = field(default_factory=list)
    superseded_drafts: list[str] = field(default_factory=list)
    revision_drafts: list[str] = field(default_factory=list)
    not_extracted: list[str] = field(default_factory=list)
    invalid: list[tuple[str, str]] = field(default_factory=list)


def prefix_key(prefix: str) -> str:
    """Column name of a note prefix: "OVERRIDE:" -> "override", "PORT-LIMIT:" -> "port_limit"."""
    return prefix.rstrip(":").lower().replace("-", "_")


def note_prefix_counts(record: CatalogRecord) -> dict[str, int]:
    counts = {p: 0 for p in NOTE_PREFIXES}
    for fr in [*record.fields.values(), *record.review_fields.values()]:
        note = fr.review_note.strip().upper()
        for p in NOTE_PREFIXES:
            if note.startswith(p):
                counts[p] += 1
    return counts


def acceptance(record: CatalogRecord) -> tuple[int, int]:
    """(confirmed, extraction fields with a model value). Review fields have no model value."""
    with_model = [fr for fr in record.fields.values() if fr.model is not None and fr.model.value is not None]
    return sum(fr.review_status is ReviewStatus.CONFIRMED for fr in with_model), len(with_model)


def _row(record: CatalogRecord, file: str, earlier: list[CatalogRecord] = ()) -> dict:
    counts = {s: 0 for s in STATUSES}
    for fr in [*record.fields.values(), *record.review_fields.values()]:
        counts[fr.review_status.value] += 1
    acc_n, acc_d = acceptance(record)
    ex, rv = record.extraction, record.review
    return {
        "component_id": record.component_id, "status": "Approved" if rv.approved else "Draft",
        "version": record.version if rv.approved else None,
        "component_type": record.component_type, "product": record.product, "manufacturer": record.manufacturer,
        **counts, **na_counts(record),
        **{prefix_key(p): n for p, n in note_prefix_counts(record).items()},
        "model_values": acc_d, "confirmed_of_model": acc_n,
        "acceptance_rate": round(acc_n / acc_d, 3) if acc_d else None,
        "active_review_s": rv.active_review_s, "idle_excluded_s": rv.idle_excluded_s, "reviewer": rv.reviewer,
        "supersedes": record.revision.supersedes if record.revision else None,
        "first_review_s": (earlier[0].review.active_review_s if earlier else rv.active_review_s),
        "correction_review_s": (sum(r.review.active_review_s for r in earlier[1:]) + rv.active_review_s
                                if earlier else 0.0),
        "approved_at": rv.approved_at.isoformat() if rv.approved_at else None,
        "attempts": ex.attempts, "manual_fill": ex.manual_fill, "extraction_latency_s": ex.latency_s,
        "extraction_cost_usd": ex.cost_usd, "model_id": ex.model_id, "prompt_version": ex.prompt_version,
        "record_sha256": record.record_sha256, "file": file,
    }


def load_overview(cfg: dict | None = None) -> CatalogOverview:
    cfg = cfg or load_config()
    cat, ds = dir_for("catalog", cfg), dir_for("datasheets", cfg)
    ov = CatalogOverview()
    approved: dict[str, tuple[CatalogRecord, str]] = {}
    all_versions: dict[str, list[CatalogRecord]] = {}
    drafts: dict[str, tuple[CatalogRecord, str]] = {}
    for path in sorted(cat.glob("*.json")):
        try:
            rec = load_model(CatalogRecord, path)
        except (ValidationError, ValueError) as e:
            ov.invalid.append((path.name, str(e).splitlines()[0][:200]))
            continue
        if rec.review.approved:
            all_versions.setdefault(rec.component_id, []).append(rec)
            prev = approved.get(rec.component_id)
            if prev is None or rec.version > prev[0].version:
                approved[rec.component_id] = (rec, path.name)
        else:
            drafts[rec.component_id] = (rec, path.name)
    for cid in sorted(set(approved) | set(drafts)):
        if cid in approved:
            rec = approved[cid][0]
            earlier = sorted((r for r in all_versions[cid] if r.version < rec.version), key=lambda r: r.version)
            ov.rows.append(_row(*approved[cid], earlier))
            if cid in drafts:
                (ov.revision_drafts if drafts[cid][0].version > rec.version
                 else ov.superseded_drafts).append(drafts[cid][1])
        else:
            ov.rows.append(_row(*drafts[cid]))
    known = set(approved) | set(drafts)
    ov.not_extracted = sorted(p.stem for p in ds.glob("*.pdf") if p.stem not in known)
    return ov


def summary(ov: CatalogOverview) -> dict:
    appr = [r for r in ov.rows if r["status"] == "Approved"]
    times = [r["first_review_s"] for r in appr if r["first_review_s"]]
    def total(key, rows=ov.rows):
        return sum(r[key] for r in rows)
    return {
        "approved": len(appr), "drafts": len(ov.rows) - len(appr), "not_extracted": len(ov.not_extracted),
        "invalid_files": len(ov.invalid),
        "median_review_min": round(statistics.median(times) / 60, 1) if times else None,
        "correction_review_min": round(total("correction_review_s", appr) / 60, 1),
        "corrected_versions": sum(1 for r in appr if r["supersedes"]),
        "corrected_plus_filled": total("corrected", appr) + total("filled", appr),
        "model_values_approved": total("model_values", appr),
        "confirmed_of_model_approved": total("confirmed_of_model", appr),
        "acceptance_rate": (round(total("confirmed_of_model", appr) / total("model_values", appr), 3)
                            if total("model_values", appr) else None),
        "fields_reviewed_in_approved": 25 * len(appr),
        "na_type_default_approved": total("na_type_default", appr),
        "na_reviewer_approved": total("na_reviewer", appr),
        "hallucination_notes": total("hallucination"), "conflict_notes": total("conflict"),
        "variant_notes": total("variant"), "override_notes": total("override"),
        "port_limit_notes": total("port_limit"),
        "extraction_cost_usd": round(total("extraction_cost_usd"), 4),
        "manual_fill": sum(1 for r in ov.rows if r["manual_fill"]),
    }
