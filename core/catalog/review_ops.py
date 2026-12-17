"""Review logic used by the Review page (kept out of app/ so it can be unit tested).

Table rows <-> CatalogRecord, review time, approval, grounding check and evidence highlights.
All validation is done by the CatalogRecord model (page + quote rules, value format, no
pending on approval, record hash).
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from pathlib import Path

import pymupdf
from pydantic import ValidationError

from core.extraction.adapters.pdf_utils import page_texts
from core.extraction.fields import FIELD_BY_NAME, REVIEW_FIELD_BY_NAME
from core.extraction.grounding import _norm_text, evidence_grounded
from core.io import save_model
from core.paths import dir_for, load_config

from .applicability import DEFAULT_NA
from .models import CatalogRecord, ReviewInfo, ReviewStatus, same_unit, seal_record

STATUSES = [s.value for s in ReviewStatus]
EXTRACTION_STATUSES = STATUSES
REVIEW_FIELD_ALLOWED = (ReviewStatus.FILLED, ReviewStatus.NOT_DOCUMENTED, ReviewStatus.NOT_APPLICABLE)
REVIEW_FIELD_STATUSES = [ReviewStatus.PENDING.value] + [s.value for s in REVIEW_FIELD_ALLOWED]


class ReviewError(ValueError):
    pass


def _value_to_text(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    return "" if v is None else str(v)


def rows_for(record: CatalogRecord, group: str) -> list[dict]:
    """group: 'fields' (20 extraction fields) or 'review_fields' (5 manual fields)."""
    specs = FIELD_BY_NAME if group == "fields" else REVIEW_FIELD_BY_NAME
    out = []
    for name, fr in getattr(record, group).items():
        m = fr.model
        out.append({
            "field": name, "type": specs[name].ftype,
            "model_value": "" if m is None or m.value is None else m.value,
            "model_page": None if m is None else m.page,
            "value": _value_to_text(fr.final.value), "unit": fr.final.unit or "",
            "pages": ", ".join(str(p) for p in fr.final.pages), "evidence": fr.final.evidence or "",
            "status": fr.review_status.value, "note": fr.review_note,
            "type_default": "NA" if name in DEFAULT_NA[record.component_type] else "",
            "na_source": fr.na_source or "",
        })
    return out


OVERRIDE_PREFIX = "OVERRIDE:"


def _has_model_value(fr) -> bool:
    return fr.model is not None and fr.model.value is not None and str(fr.model.value).strip() != ""


def apply_type_defaults(record: CatalogRecord) -> tuple[CatalogRecord, list[str], list[str]]:
    """Set the REVIEW_GUIDE §6 default not_applicable on a draft (called when the draft is opened).

    Only `pending` fields that are default-NA for the component type and have no model value are set,
    with na_source "type_default". A default-NA field WITH a model value stays pending: the reviewer must
    decide (HALLUCINATION -> not_applicable, or the function exists -> OVERRIDE). Reviewed fields are untouched.
    Returns (record, fields set now, default-NA fields with a model value still pending).
    """
    if record.review.approved:
        raise ReviewError("approved records are read-only; type defaults are applied to drafts only")
    data = record.model_dump(mode="json")
    applied, to_check = [], []
    for group in ("fields", "review_fields"):
        for name, fr in getattr(record, group).items():
            if name not in DEFAULT_NA[record.component_type] or fr.review_status is not ReviewStatus.PENDING:
                continue
            if _has_model_value(fr):
                to_check.append(name)
                continue
            data[group][name].update(final={"value": None, "unit": None, "pages": [], "evidence": None},
                                     review_status=ReviewStatus.NOT_APPLICABLE.value, na_source="type_default")
            applied.append(name)
    if not applied:
        return record, applied, to_check
    data["record_sha256"] = None
    return CatalogRecord.model_validate(data), applied, to_check


def override_errors(record: CatalogRecord, groups: tuple[str, ...] = ("fields", "review_fields")) -> list[str]:
    """A departure from REVIEW_GUIDE §6 needs a note starting with OVERRIDE: (amendment A2), in both directions:
    a default-NA field reviewed as anything but not_applicable, and not_applicable on a field §6 reviews normally."""
    errors = []
    for group in groups:
        for name, fr in getattr(record, group).items():
            if fr.review_status is ReviewStatus.PENDING or fr.review_note.strip().upper().startswith(OVERRIDE_PREFIX):
                continue
            default_na = name in DEFAULT_NA[record.component_type]
            is_na = fr.review_status is ReviewStatus.NOT_APPLICABLE
            if default_na and not is_na:
                errors.append(f"{name}: default not_applicable for {record.component_type} (REVIEW_GUIDE §6); "
                              f"status '{fr.review_status.value}' needs a note starting with {OVERRIDE_PREFIX}")
            elif is_na and not default_na:
                errors.append(f"{name}: reviewed normally for {record.component_type} (REVIEW_GUIDE §6); "
                              f"not_applicable needs a note starting with {OVERRIDE_PREFIX}")
    return errors


def confirmed_unit_errors(record: CatalogRecord, groups: tuple[str, ...] = ("fields", "review_fields")) -> list[str]:
    """'confirmed' = value AND unit exactly as the model gave them (M2-11); a changed unit is a correction."""
    errors = []
    for group in groups:
        for name, fr in getattr(record, group).items():
            if (fr.review_status is ReviewStatus.CONFIRMED and fr.model is not None
                    and not same_unit(fr.final.unit, fr.model.unit)):
                errors.append(f"{name}: confirmed unit {fr.final.unit!r} differs from the model unit "
                              f"{fr.model.unit!r}; use 'corrected'")
    return errors


RANGE_BOUND_MARKER = re.compile(r"[<>≤≥]|(?<![a-z])(?:up\s*to|max(?:imum)?|min(?:imum)?)(?![a-z])", re.IGNORECASE)
ONE_BOUND_RULE = ("REVIEW_GUIDE §4: a range stated with only one bound → status not_documented, with the stated "
                  "bound and its page in the note; do not write X..X or invent the other bound")


def range_bound_errors(record: CatalogRecord, groups: tuple[str, ...] = ("fields",)) -> list[str]:
    """A range value must give both bounds (M2-12). The Stage 2 parser reads '..6', '6..', '<6', 'up to 6' and
    'max 6' as 6..6, which turns "up to 6S" into exactly 6S (false R3 Conflict); normalize.py stays unchanged, so
    these are refused here. A single number X is still accepted as X..X (REVIEW_GUIDE §4)."""
    errors = []
    for group in groups:
        specs = FIELD_BY_NAME if group == "fields" else REVIEW_FIELD_BY_NAME
        for name, fr in getattr(record, group).items():
            v = fr.final.value
            if (specs[name].ftype != "range" or fr.review_status.value not in ("confirmed", "corrected", "filled")
                    or not isinstance(v, str)):
                continue
            marker = RANGE_BOUND_MARKER.search(v)
            if marker:
                errors.append(f"{name}: range {v!r} contains the bound marker {marker.group(0)!r}; {ONE_BOUND_RULE}")
                continue
            if ".." in v:
                lo, _, hi = v.partition("..")
                missing = [side for side, part in (("lower", lo), ("upper", hi)) if not part.strip()]
                if missing:
                    errors.append(f"{name}: range {v!r} has no {' and no '.join(missing)} bound; {ONE_BOUND_RULE}")
    return errors


def review_field_status_errors(record: CatalogRecord, groups: tuple[str, ...] = ("review_fields",)) -> list[str]:
    """The 5 review fields have no model value: only filled / not_documented / not_applicable (M2-13).
    Checked on Save/Approve, not in the model, so records approved with 'confirmed' before this still load."""
    if "review_fields" not in groups:
        return []
    return [f"{name}: review fields are filled manually; status '{fr.review_status.value}' is not allowed, use "
            f"'filled', 'not_documented' or 'not_applicable'"
            for name, fr in record.review_fields.items()
            if fr.review_status is not ReviewStatus.PENDING and fr.review_status not in REVIEW_FIELD_ALLOWED]


def na_counts(record: CatalogRecord) -> dict[str, int]:
    """not_applicable split by origin. NA without na_source (records before M2-9) was set by the reviewer."""
    out = {"na_type_default": 0, "na_reviewer": 0}
    for fr in [*record.fields.values(), *record.review_fields.values()]:
        if fr.review_status is ReviewStatus.NOT_APPLICABLE:
            out["na_type_default" if fr.na_source == "type_default" else "na_reviewer"] += 1
    return out


def _parse_pages(text, field: str) -> list[int]:
    if text is None or (isinstance(text, float) and text != text):
        return []
    parts = [p.strip() for p in str(text).replace(";", ",").split(",") if p.strip()]
    try:
        pages = [int(float(p)) for p in parts]
    except ValueError:
        raise ReviewError(f"{field}: pages must be numbers like '3' or '3, 4'") from None
    return pages


def _clean(v) -> str | None:
    if v is None or (isinstance(v, float) and v != v):
        return None
    s = str(v).strip()
    return s or None


def _parse_value(text, ftype: str):
    s = _clean(text)
    if s is None:
        return None
    if ftype == "boolean" and s.lower() in ("true", "false"):
        return s.lower() == "true"
    return s


def apply_rows(record: CatalogRecord, group: str, rows: list[dict]) -> CatalogRecord:
    """Return a validated copy of `record` with `group` updated from the editor rows.
    not_documented / not_applicable clear value, unit, pages and evidence (they carry no value)."""
    if record.review.approved:
        raise ReviewError("approved records are read-only; a change is a new version")
    specs = FIELD_BY_NAME if group == "fields" else REVIEW_FIELD_BY_NAME
    data = record.model_dump(mode="json")
    by_name = {r["field"]: r for r in rows}
    if set(by_name) != set(data[group]):
        raise ReviewError(f"{group}: rows do not match the record fields")
    for name, r in by_name.items():
        status = str(r.get("status") or "pending")
        if status not in STATUSES:
            raise ReviewError(f"{name}: unknown status {status!r}")
        empty = status in (ReviewStatus.NOT_DOCUMENTED.value, ReviewStatus.NOT_APPLICABLE.value)
        data[group][name]["final"] = {
            "value": None if empty else _parse_value(r.get("value"), specs[name].ftype),
            "unit": None if empty else _clean(r.get("unit")),
            "pages": [] if empty else _parse_pages(r.get("pages"), name),
            "evidence": None if empty else _clean(r.get("evidence")),
        }
        data[group][name]["review_status"] = status
        data[group][name]["review_note"] = _clean(r.get("note")) or ""
        prev = getattr(record, group)[name]
        if status != ReviewStatus.NOT_APPLICABLE.value:
            na_source = None
        elif prev.review_status is ReviewStatus.NOT_APPLICABLE and prev.na_source:
            na_source = prev.na_source
        else:
            na_source = "reviewer"
        data[group][name]["na_source"] = na_source
    data["record_sha256"] = None
    out = CatalogRecord.model_validate(data)
    errors = (review_field_status_errors(out, (group,)) + range_bound_errors(out, (group,))
              + confirmed_unit_errors(out, (group,)) + override_errors(out, (group,)))
    if errors:
        raise ReviewError("; ".join(errors))
    return out


def reset_field(record: CatalogRecord, name: str) -> CatalogRecord:
    """Back to the model value (or empty for manual fields), status pending."""
    if record.review.approved:
        raise ReviewError("approved records are read-only")
    data = record.model_dump(mode="json")
    group = "fields" if name in data["fields"] else "review_fields"
    m = data[group][name]["model"]
    data[group][name]["final"] = ({"value": m["value"], "unit": m["unit"],
                                   "pages": [m["page"]] if m["page"] else [], "evidence": m["evidence"]}
                                  if m else {"value": None, "unit": None, "pages": [], "evidence": None})
    data[group][name]["review_status"] = "pending"
    data[group][name]["na_source"] = None
    data["record_sha256"] = None
    return CatalogRecord.model_validate(data)


def progress(record: CatalogRecord) -> tuple[int, int]:
    all_f = [*record.fields.values(), *record.review_fields.values()]
    return sum(f.review_status is not ReviewStatus.PENDING for f in all_f), len(all_f)


def status_counts(record: CatalogRecord) -> dict[str, int]:
    counts = {s: 0 for s in STATUSES}
    for f in [*record.fields.values(), *record.review_fields.values()]:
        counts[f.review_status.value] += 1
    return counts


@dataclass
class ReviewClock:
    """Active review time, advanced only at interactions (each Streamlit rerun calls tick()).

    A gap between two interactions counts at most `idle_limit_s`; the rest goes to `idle_excluded_s`.
    So an unattended open tab adds at most one idle limit, not hours. Paused time never counts.
    Totals are absolute (they start from the saved record), so saving twice never adds time twice.
    """
    elapsed_s: float
    idle_limit_s: float
    idle_excluded_s: float = 0.0
    running: bool = True
    last_tick: float | None = None
    last_flush: float | None = None

    @classmethod
    def from_record(cls, record: CatalogRecord, idle_limit_s: float, now: float, running: bool = True):
        return cls(elapsed_s=float(record.review.active_review_s), idle_limit_s=float(idle_limit_s),
                   idle_excluded_s=float(record.review.idle_excluded_s or 0.0), running=running, last_tick=now)

    def tick(self, now: float) -> float:
        """Credit the time since the last interaction; return the seconds excluded as idle in this gap."""
        if self.last_tick is None or not self.running:
            self.last_tick = now
            return 0.0
        gap = max(0.0, now - self.last_tick)
        credit = min(gap, self.idle_limit_s)
        self.elapsed_s += credit
        self.idle_excluded_s += gap - credit
        self.last_tick = now
        return gap - credit

    def pause(self, now: float) -> None:
        self.tick(now)
        self.running = False

    def resume(self, now: float) -> None:
        self.running = True
        self.last_tick = now

    def due_flush(self, now: float, every_s: float) -> bool:
        return self.last_flush is None or now - self.last_flush >= every_s


def with_review_time(record: CatalogRecord, active_s: float, reviewer: str | None,
                     started_at: dt.datetime | None, idle_excluded_s: float | None = None) -> CatalogRecord:
    """Totals are absolute; max() keeps the larger value if two sessions saved the same draft (no double count)."""
    idle_old = record.review.idle_excluded_s
    idle = idle_old if idle_excluded_s is None else round(max(idle_excluded_s, idle_old or 0.0), 1)
    rv = record.review.model_copy(update={
        "active_review_s": round(max(active_s, record.review.active_review_s), 1),
        "idle_excluded_s": idle,
        "reviewer": reviewer or record.review.reviewer,
        "started_at": record.review.started_at or started_at,
    })
    return record.model_copy(update={"review": rv})


def flush_review_time(draft_path: Path, clock: ReviewClock, started_at: dt.datetime | None,
                      reviewer: str | None, now: float) -> bool:
    """Write ONLY the review time block to the draft on disk (field edits not saved yet are untouched).
    Returns False for approved or missing files (nothing written)."""
    if not draft_path.exists():
        return False
    from core.io import load_model
    rec = load_model(CatalogRecord, draft_path)
    if rec.review.approved:
        return False
    rec = with_review_time(rec, clock.elapsed_s, reviewer, started_at, clock.idle_excluded_s)
    save_model(rec, draft_path)
    clock.last_flush = now
    return True


def approve(record: CatalogRecord, now: dt.datetime, reviewer: str | None = None) -> CatalogRecord:
    if record.review.approved:
        raise ReviewError("already approved")
    if not (reviewer or record.review.reviewer):
        raise ReviewError("enter the reviewer name before approving")
    errors = (review_field_status_errors(record) + range_bound_errors(record) + confirmed_unit_errors(record)
              + override_errors(record))
    if errors:
        raise ReviewError("; ".join(errors))
    if record.version > 1:
        from core.io import load_model
        prev_path = dir_for("catalog", load_config()) / f"{record.revision.supersedes}.json"
        if not prev_path.exists() or load_model(CatalogRecord, prev_path).record_sha256 != record.revision.supersedes_sha256:
            raise ReviewError(f"{record.revision.supersedes} is missing or changed; cannot approve {record.ref}")
    rv = record.review.model_copy(update={"approved": True, "approved_at": now,
                                          "reviewer": reviewer or record.review.reviewer})
    return seal_record(record.model_copy(update={"review": rv}))


def save_approved(record: CatalogRecord, cfg: dict | None = None) -> Path:
    if not record.review.approved or record.record_sha256 is None:
        raise ReviewError("record is not approved and sealed")
    path = dir_for("catalog", cfg or load_config()) / f"{record.ref}.json"
    if path.exists():
        raise ReviewError(f"{path.name} exists; approved records are never overwritten")
    from core.io import dump_json_text
    with path.open("x", encoding="utf-8", newline="\n") as fh:
        fh.write(dump_json_text(record.model_dump(mode="json")))
    return path


def save_draft_progress(record: CatalogRecord, cfg: dict | None = None) -> Path:
    if record.review.approved:
        raise ReviewError("approved records are not saved as drafts")
    return save_model(record, dir_for("catalog", cfg or load_config()) / f"{record.component_id}.draft.json")


def new_version_draft(approved: CatalogRecord, reason: str, now: dt.datetime) -> CatalogRecord:
    """Draft @v(n+1) from the approved @vn: same fields and statuses (the reviewer changes only what is wrong),
    a required reason, and its own review time (starts at 0; the time of @vn stays in @vn)."""
    if not approved.review.approved or approved.record_sha256 is None:
        raise ReviewError("a new version starts from an approved, sealed record")
    data = approved.model_dump(mode="json")
    data.update(version=approved.version + 1, record_sha256=None,
                review=ReviewInfo().model_dump(mode="json"),
                revision={"supersedes": approved.ref, "supersedes_sha256": approved.record_sha256,
                          "reason": reason, "created_at": now.isoformat()})
    try:
        return CatalogRecord.model_validate(data)
    except ValidationError as e:
        raise ReviewError("; ".join(x["msg"] for x in e.errors())) from None


def start_new_version(component_id: str, reason: str, now: dt.datetime, cfg: dict | None = None) -> Path:
    """Write the @v(n+1) draft for the LATEST approved version. @vn is never changed.
    A leftover draft of an already approved version is moved to data/catalog/superseded/ (never deleted);
    a draft of a newer, unapproved version is refused (finish or discard it first)."""
    from core.io import load_model
    from .drafts import approved_paths, draft_path
    cfg = cfg or load_config()
    versions = approved_paths(component_id, cfg)
    if not versions:
        raise ReviewError(f"{component_id} has no approved record")
    latest = load_model(CatalogRecord, versions[-1])
    draft = new_version_draft(latest, reason, now)
    dpath = draft_path(component_id, cfg)
    if dpath.exists():
        old = load_model(CatalogRecord, dpath)
        if old.version > latest.version:
            raise ReviewError(f"{dpath.name} is already a draft of @v{old.version}; finish it in Review first")
        archive = dpath.parent / "superseded" / f"{component_id}.draft.v{old.version}.json"
        if archive.exists():
            raise ReviewError(f"{archive.name} exists in superseded/; move it away first")
        archive.parent.mkdir(exist_ok=True)
        dpath.replace(archive)
    return save_model(draft, dpath)


def correction_summary(record: CatalogRecord) -> str:
    """Short summary of an approved correction version (shown on the Review page)."""
    rv = record.revision
    return (f"### {record.review.approved_at:%Y-%m-%d} · Catalog correction · {record.ref}\n"
            f"{record.ref} supersedes {rv.supersedes} (record SHA-256 {rv.supersedes_sha256[:12]}…), "
            f"approved by {record.review.reviewer}; new record SHA-256 {record.record_sha256[:12]}…. "
            f"Reason: {rv.reason} {rv.supersedes} is kept and stays valid; the catalog and the engine use "
            f"{record.ref}. Review time of this version: {record.review.active_review_s:.0f} s.\n")


def grounded_map(record: CatalogRecord, pdf_path: Path, threshold: int) -> dict[str, bool | None]:
    """Same check as the Stage 2 evidence-grounding metric: quote found on the cited page?"""
    pages = tuple(_norm_text(t) for t in page_texts(pdf_path)) if pdf_path.exists() else None
    out = {}
    for group in (record.fields, record.review_fields):
        for name, fr in group.items():
            page = fr.final.pages[0] if fr.final.pages else None
            out[name] = evidence_grounded(pages, page, fr.final.evidence, threshold)
    return out


def evidence_annotations(pdf_path: Path, page: int | None, quote: str | None,
                         color: str = "red") -> list[dict]:
    """Highlight boxes for streamlit-pdf-viewer (exact search of the first 80 characters)."""
    if not quote or not page or not pdf_path.exists():
        return []
    with pymupdf.open(pdf_path) as doc:
        if not 1 <= page <= doc.page_count:
            return []
        rects = doc[page - 1].search_for(quote.strip()[:80])
    return [{"page": page, "x": r.x0, "y": r.y0, "width": r.width, "height": r.height, "color": color}
            for r in rects]
