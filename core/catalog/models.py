"""Catalog record: one reviewed component (note 92 section 2).

File names: data/catalog/<component_id>.draft.json (draft) and
data/catalog/<component_id>@v<n>.json (approved, read-only afterwards).
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from enum import Enum
from typing import Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

from core.extraction.fields import (FIELD_BY_NAME, FIELD_NAMES, REVIEW_FIELD_BY_NAME, REVIEW_FIELD_NAMES,
                                    FieldSpec)
from core.extraction.normalize import NUM_RE, convert, normalize, parse_num, split_unit
from core.extraction.schema import FieldValue
from core.hashing import sha256_json

ComponentType = Literal["flight_controller", "gnss", "telemetry_radio", "rc_receiver", "bec", "power_module"]
COMPONENT_ID_RE = r"^[a-z0-9][a-z0-9_]*$"


class ReviewStatus(str, Enum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    CORRECTED = "corrected"
    FILLED = "filled"
    NOT_DOCUMENTED = "not_documented"
    NOT_APPLICABLE = "not_applicable"


VALUE_STATUSES = {ReviewStatus.CONFIRMED, ReviewStatus.CORRECTED, ReviewStatus.FILLED}
EMPTY_STATUSES = {ReviewStatus.NOT_DOCUMENTED, ReviewStatus.NOT_APPLICABLE}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FinalValue(_Strict):
    """Value used by the rules after review. Extraction fields keep the Stage 2 string format
    (e.g. "4.75..5.5"); the boolean review field uses true/false."""
    value: Optional[Union[StrictBool, str]] = None
    unit: Optional[str] = None
    pages: list[int] = Field(default_factory=list)
    evidence: Optional[str] = None

    @field_validator("pages")
    @classmethod
    def _pages_positive(cls, v: list[int]) -> list[int]:
        if any(p < 1 for p in v):
            raise ValueError("pages are 1-based physical PDF pages")
        return v


def same_unit(a: Optional[str], b: Optional[str]) -> bool:
    """Units compared exactly as written (after trimming; empty = no unit). No unit conversion (M2-11)."""
    return ((a or "").strip() or None) == ((b or "").strip() or None)


class FieldReview(_Strict):
    model: Optional[FieldValue] = None
    final: FinalValue = Field(default_factory=FinalValue)
    review_status: ReviewStatus = ReviewStatus.PENDING
    review_note: str = ""
    na_source: Optional[Literal["type_default", "reviewer"]] = None

    @model_validator(mode="after")
    def _status_rules(self):
        s, f = self.review_status, self.final
        if s in VALUE_STATUSES:
            if f.value is None or (isinstance(f.value, str) and not f.value.strip()):
                raise ValueError(f"status '{s.value}' needs a final value")
            if not f.pages or not (f.evidence or "").strip():
                raise ValueError(f"status '{s.value}' needs page(s) and an evidence quote")
        if s in EMPTY_STATUSES and f.value is not None:
            raise ValueError(f"status '{s.value}' must not carry a value")
        if self.na_source is not None and s is not ReviewStatus.NOT_APPLICABLE:
            raise ValueError("na_source is only set for status 'not_applicable'")
        if s is ReviewStatus.CONFIRMED and self.model is not None and f.value != self.model.value:
            raise ValueError("confirmed value differs from the model value; use 'corrected'")
        if s is ReviewStatus.CORRECTED:
            if self.model is None:
                raise ValueError("'corrected' needs a model value to correct")
            if f.value == self.model.value and same_unit(f.unit, self.model.unit):
                raise ValueError("'corrected' value and unit equal the model output; use 'confirmed'")
        return self


def check_value_format(spec: FieldSpec, value, unit: Optional[str]) -> Optional[str]:
    """Return an error message if the value does not match the field type, else None."""
    if spec.ftype == "boolean":
        return None if isinstance(value, bool) else "expected true or false"
    if isinstance(value, bool):
        return "true/false is only allowed for boolean fields"
    if spec.name in FIELD_BY_NAME:
        n = normalize(spec.name, value, unit)
        return None if n.ok else (n.note or f"cannot parse '{value}' as {spec.ftype}")
    if spec.ftype == "text":
        return None if value.strip() else "empty text"
    if spec.ftype == "number":
        v, u = split_unit(value, unit)
        toks = NUM_RE.findall(v)
        if len(toks) != 1 or parse_num(toks[0]) is None:
            return f"expected one number in '{value}'"
        c, note = convert(parse_num(toks[0]), u, spec.unit)
        return None if c is not None else note
    return f"unsupported review field type '{spec.ftype}'"


class Document(_Strict):
    file: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_url: Optional[str] = None
    downloaded_on: Optional[dt.date] = None
    source_type: Literal["native_pdf", "scanned_pdf", "web_print"] = "native_pdf"


class ExtractionInfo(_Strict):
    run_id: Optional[str] = None
    model_id: Optional[str] = None
    model_version: Optional[str] = None
    prompt_version: Optional[str] = None
    attempts: int = Field(0, ge=0)
    schema_valid: bool = False
    manual_fill: bool = False
    latency_s: float = Field(0.0, ge=0)
    tokens_in: int = Field(0, ge=0)
    tokens_out: int = Field(0, ge=0)
    cost_usd: float = Field(0.0, ge=0)


class ReviewInfo(_Strict):
    reviewer: Optional[str] = None
    started_at: Optional[dt.datetime] = None
    approved_at: Optional[dt.datetime] = None
    active_review_s: float = Field(0.0, ge=0)
    idle_excluded_s: Optional[float] = Field(None, ge=0)
    approved: bool = False


class Revision(_Strict):
    """Why this version exists (REVIEW_GUIDE §7, M2-10): a correction of the previous approved version."""
    supersedes: str = Field(pattern=r"^[a-z0-9][a-z0-9_]*@v[1-9]\d*$")
    supersedes_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    reason: str
    created_at: dt.datetime

    @field_validator("reason")
    @classmethod
    def _reason_required(cls, v: str) -> str:
        if len(v.strip()) < 10:
            raise ValueError("a new version needs a reason (at least 10 characters)")
        return v.strip()


class CatalogRecord(_Strict):
    component_id: str = Field(pattern=COMPONENT_ID_RE)
    version: int = Field(1, ge=1)
    component_type: ComponentType
    manufacturer: str
    product: str
    document: Document
    extraction: ExtractionInfo = Field(default_factory=ExtractionInfo)
    fields: dict[str, FieldReview]
    review_fields: dict[str, FieldReview]
    functions: list[str] = Field(default_factory=list)
    review: ReviewInfo = Field(default_factory=ReviewInfo)
    revision: Optional[Revision] = None
    record_sha256: Optional[str] = Field(None, pattern=r"^[0-9a-f]{64}$")

    @property
    def ref(self) -> str:
        return f"{self.component_id}@v{self.version}"

    def compute_sha256(self) -> str:
        data = self.model_dump(mode="json", exclude={"record_sha256"})
        if data["review"].get("idle_excluded_s") is None:
            data["review"].pop("idle_excluded_s", None)
        if data.get("revision") is None:
            data.pop("revision", None)
        for group in ("fields", "review_fields"):
            for fr in data[group].values():
                if fr.get("na_source") is None:
                    fr.pop("na_source", None)
        return sha256_json(data)

    @model_validator(mode="after")
    def _record_rules(self):
        if self.version == 1 and self.revision is not None:
            raise ValueError("version 1 has no revision block")
        if self.version > 1:
            if self.revision is None:
                raise ValueError(f"version {self.version} needs a revision block (reason, superseded version)")
            if self.revision.supersedes != f"{self.component_id}@v{self.version - 1}":
                raise ValueError(f"revision.supersedes must be {self.component_id}@v{self.version - 1}")
        if set(self.fields) != set(FIELD_NAMES):
            raise ValueError(f"fields must be exactly the 20 extraction fields; "
                             f"missing {sorted(set(FIELD_NAMES) - set(self.fields))}, "
                             f"unknown {sorted(set(self.fields) - set(FIELD_NAMES))}")
        if set(self.review_fields) != set(REVIEW_FIELD_NAMES):
            raise ValueError(f"review_fields must be exactly {REVIEW_FIELD_NAMES}")
        errors = []
        for group, specs in ((self.fields, FIELD_BY_NAME), (self.review_fields, REVIEW_FIELD_BY_NAME)):
            for name, fr in group.items():
                if group is self.review_fields and fr.review_status is ReviewStatus.CORRECTED:
                    errors.append(f"{name}: review fields are filled manually; use 'filled'")
                if fr.review_status in VALUE_STATUSES:
                    err = check_value_format(specs[name], fr.final.value, fr.final.unit)
                    if err:
                        errors.append(f"{name}: {err}")
        if errors:
            raise ValueError("; ".join(errors))
        if self.review.approved:
            pending = [n for g in (self.fields, self.review_fields) for n, fr in g.items()
                       if fr.review_status is ReviewStatus.PENDING]
            if pending:
                raise ValueError(f"cannot approve: pending fields {pending}")
            if self.review.approved_at is None:
                raise ValueError("approved record needs review.approved_at")
            if self.record_sha256 is None:
                raise ValueError("approved record needs record_sha256 (use seal_record)")
        if self.record_sha256 is not None and self.record_sha256 != self.compute_sha256():
            raise ValueError("record_sha256 does not match the record content")
        return self


def seal_record(record: CatalogRecord) -> CatalogRecord:
    """Return a validated copy with record_sha256 set (call after approval)."""
    data = record.model_dump(mode="json", exclude={"record_sha256"})
    data["record_sha256"] = record.compute_sha256()
    return CatalogRecord.model_validate(data)


def record_filename(record: CatalogRecord) -> str:
    return f"{record.ref}.json" if record.review.approved else f"{record.component_id}.draft.json"


REF_RE = re.compile(r"^([a-z0-9][a-z0-9_]*)@v([1-9]\d*)$")


@dataclass(frozen=True)
class Lookup:
    kind: Literal["value", "missing", "not_applicable"]
    field: str
    value: object = None
    unit: Optional[str] = None
    pages: tuple = ()
    evidence: Optional[str] = None
    review_status: Optional[str] = None
    reason: str = ""


def usable_value(record: CatalogRecord, name: str) -> Lookup:
    """Value a rule may use, or why it may not.

    missing        -> record not approved, or field pending / not_documented  (rule: Unknown)
    not_applicable -> field marked not_applicable                             (rule: Not applicable)
    value          -> confirmed / corrected / filled
    Rule-specific defaults (e.g. R5 treats a not_documented logic_5v_tolerant as False)
    are applied in the rule, never here.
    """
    group = record.fields if name in record.fields else record.review_fields
    fr = group[name]
    st = fr.review_status
    if not record.review.approved:
        return Lookup("missing", name, review_status=st.value, reason="record not approved")
    if st in (ReviewStatus.PENDING, ReviewStatus.NOT_DOCUMENTED):
        return Lookup("missing", name, review_status=st.value, reason=f"field {st.value}")
    if st is ReviewStatus.NOT_APPLICABLE:
        return Lookup("not_applicable", name, review_status=st.value)
    f = fr.final
    return Lookup("value", name, f.value, f.unit, tuple(f.pages), f.evidence, st.value)
