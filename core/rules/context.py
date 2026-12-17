from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from core.catalog.models import REF_RE, CatalogRecord, Lookup, usable_value
import re

from core.extraction.fields import CONNECTORS

RULE_CONNECTORS = frozenset({"PIN-HEADER"})              
RULE_CONNECTOR_ALIASES = {
    "pin header": "PIN-HEADER", "pin headers": "PIN-HEADER",   
    "microusb": "MICRO-USB",                                    
}
RULE_CONNECTOR_PATTERNS = (
    (re.compile(r"^jst-gh-\d+p$"), "JST-GH"),        
)                                                   
CANONICAL_CONNECTORS = frozenset(CONNECTORS.values()) | RULE_CONNECTORS
LIST_SPLIT = re.compile(r"[;,/|\n]|\band\b", re.I)    
from core.config_model.models import BATTERY, Configuration, DataLink
from core.extraction.normalize import NUM_RE, convert, normalize, parse_num, split_unit
from core.firmware.loader import load_locked_table
from core.firmware.models import Board, FirmwareTable
from core.hashing import sha256_file
from core.io import load_model
from core.paths import dir_for, firmware_paths, load_config

from .models import InputTrace

CELL_UNITS = {"s", "cell", "cells", "s lipo", "lipo"}       
EPS = 1e-9


class EngineInputError(ValueError):
    """The inputs cannot be assessed at all (wrong firmware release, unreadable record, ...)."""


@dataclass(frozen=True)
class Params:
    mu: float
    cell_v_min: float
    cell_v_max: float
    r3_inclusive: bool


@dataclass(frozen=True)
class Got:
    """A catalog value as seen by a rule."""
    lookup: Lookup
    trace: InputTrace

    @property
    def ok(self) -> bool:
        return self.lookup.kind == "value"

    @property
    def missing(self) -> bool:
        return self.lookup.kind == "missing"

    @property
    def na(self) -> bool:
        return self.lookup.kind == "not_applicable"


class EngineContext:
    def __init__(self, config: Configuration, records: dict[str, CatalogRecord | None], fw: FirmwareTable,
                 params: Params, fw_table_path: Path, fw_table_sha256: str):
        self.config = config
        self.records = records
        self.fw = fw
        self.params = params
        self.fw_table_path = fw_table_path
        self.fw_table_sha256 = fw_table_sha256

    def component_id(self, instance: str) -> str:
        return self.config.instance(instance).component.split("@")[0]

    def record(self, instance: str) -> CatalogRecord | None:
        return self.records.get(instance)

    def component_type(self, instance: str) -> str | None:
        rec = self.record(instance)
        return rec.component_type if rec is not None and rec.review.approved else None

    def is_fc(self, instance: str) -> bool:
        """C9: approved record of type flight_controller; else a component id listed as a board."""
        t = self.component_type(instance)
        if t is not None:
            return t == "flight_controller"
        return instance != BATTERY and self.component_id(instance) in self.fw.boards

    def fc_instances(self) -> list[str]:
        return [c.instance for c in self.config.components if self.is_fc(c.instance)]

    def board(self, instance: str) -> Board | None:
        return self.fw.boards.get(self.component_id(instance))

    def fc_end(self, link: DataLink) -> tuple[str | None, str | None]:
        """(FC instance, peripheral instance) of a link; (None, None) if no end is a flight controller."""
        a, b = link.from_.instance, link.to.instance
        if self.is_fc(a) and not self.is_fc(b):
            return a, b
        if self.is_fc(b) and not self.is_fc(a):
            return b, a
        return None, None

    def endpoint(self, link: DataLink, instance: str):
        return link.from_ if link.from_.instance == instance else link.to

    def get(self, instance: str, field: str) -> Got:
        rec = self.record(instance)
        if rec is None:
            lk = Lookup("missing", field, reason="component not in catalog")
        else:
            lk = usable_value(rec, field)
        trace = InputTrace(source="catalog", component=instance, field=field, value=lk.value, unit=lk.unit,
                           pages=list(lk.pages), evidence=lk.evidence,
                           review_status=lk.review_status or ("not in catalog" if rec is None else None))
        return Got(lk, trace)

    @staticmethod
    def is_cells(got: Got) -> bool:
        v, u = split_unit(str(got.lookup.value), got.lookup.unit)
        return (u or "").strip().lower().rstrip(".") in CELL_UNITS

    @staticmethod
    def as_range(got: Got, field: str, cells: bool = False) -> tuple[float, float] | None:
        """Range in canonical unit; for a value in cells (S) the cell numbers themselves (never x 3.7 V)."""
        n = normalize(field, got.lookup.value, None if cells else got.lookup.unit)
        return n.data if n.ok and n.data is not None else None

    @staticmethod
    def as_number(got: Got, field: str) -> float | None:
        n = normalize(field, got.lookup.value, got.lookup.unit)
        return float(n.data) if n.ok and n.data is not None else None

    @staticmethod
    def as_amps(got: Got) -> float | None:
        """Review field load_current_a (not in the 20 extraction fields): number + unit -> A."""
        v, u = split_unit(str(got.lookup.value), got.lookup.unit)
        toks = NUM_RE.findall(v)
        if len(toks) != 1 or parse_num(toks[0]) is None:
            return None
        c, _ = convert(parse_num(toks[0]), u, "A")
        return c

    @staticmethod
    def as_set(got: Got, field: str) -> frozenset:
        if field == "connector_types" and got.lookup.value is not None:
            return frozenset(c for c in (EngineContext.canonical_connector(p)
                                         for p in LIST_SPLIT.split(str(got.lookup.value))) if c)
        n = normalize(field, got.lookup.value, None)
        return n.data if n.ok and n.data else frozenset()

    @staticmethod
    def canonical_connector(name: str | None) -> str | None:
        """Canonical connector name (Stage 2 vocabulary). A name already in canonical form maps to itself
        (D13: "SOLDER-PAD" used to become "SOLDERPAD"); names outside the vocabulary pass through upper-cased."""
        if not name or not name.strip().strip("."):
            return None
        if name.strip().upper() in CANONICAL_CONNECTORS:
            return name.strip().upper()
        key = re.sub(r"[\s_]+", " ", name.strip().strip(".").lower())
        if key in RULE_CONNECTOR_ALIASES:
            return RULE_CONNECTOR_ALIASES[key]
        for pattern, canon in RULE_CONNECTOR_PATTERNS:
            if pattern.match(key):
                return canon
        n = normalize("connector_types", name, None)
        return next(iter(n.data)) if n.ok and n.data else None

    @classmethod
    def known_connector(cls, name: str | None) -> str | None:
        """Canonical name only if it is in the connector vocabulary, else None (harness ends, D13)."""
        c = cls.canonical_connector(name)
        return c if c in CANONICAL_CONNECTORS else None

    def fw_trace(self, field: str, value, component: str | None = None) -> InputTrace:
        return InputTrace(source="firmware_ref", component=component, field=field, value=value)

    def cfg_trace(self, field: str, value, component: str | None = None) -> InputTrace:
        return InputTrace(source="configuration", component=component, field=field, value=value)

    def param_trace(self, field: str, value) -> InputTrace:
        return InputTrace(source="config", field=field, value=value)


def load_params(cfg: dict) -> Params:
    r = cfg["rules"]
    if r.get("cell_voltage_min_v") is None or r.get("r3_bounds") not in ("inclusive", "strict"):
        raise EngineInputError("config.json rules: cell_voltage_min_v (D7) and r3_bounds (D6) must be set")
    return Params(mu=float(r["mu"]), cell_v_min=float(r["cell_voltage_min_v"]),
                  cell_v_max=float(r["cell_voltage_max_v"]), r3_inclusive=r["r3_bounds"] == "inclusive")


def resolve_ref(ref: str, catalog_dir: Path) -> Path | None:
    """Latest approved version of the component named by `ref` (M2-10, REVIEW_GUIDE §7): a configuration that
    names id@v1 uses id@v2 once @v2 is approved. Versions older than the one named are never used."""
    cid, wanted = ref.split("@v")
    best = None
    for p in catalog_dir.glob(f"{cid}@v*.json"):
        m = REF_RE.match(p.stem)
        if m and m.group(1) == cid and int(m.group(2)) >= int(wanted) and (best is None or int(m.group(2)) > best[0]):
            best = (int(m.group(2)), p)
    return best[1] if best else None


def load_records(config: Configuration, catalog_dir: Path) -> dict[str, CatalogRecord | None]:
    out: dict[str, CatalogRecord | None] = {}
    for c in config.components:
        path = resolve_ref(c.component, catalog_dir)
        if path is None:
            out[c.instance] = None
            continue
        try:
            out[c.instance] = load_model(CatalogRecord, path)
        except Exception as e:  # noqa: BLE001
            raise EngineInputError(f"{path.name} does not validate: {str(e).splitlines()[0]}") from e
    return out


def apply_masks(records: dict[str, CatalogRecord | None], masks) -> dict[str, CatalogRecord | None]:
    """Scenario overlay (M6-2, mask_field): the masked field of an in-memory COPY of the record becomes not_documented.
    The record file, its record_sha256 and the catalog lock are untouched; the report lists the masks."""
    from core.catalog.models import FinalValue, ReviewStatus
    out = dict(records)
    for m in masks or ():
        rec = out.get(m.instance)
        if rec is None:
            raise EngineInputError(f"mask {m.instance}.{m.field}: no record for {m.instance}")
        group = "fields" if m.field in rec.fields else "review_fields"
        fr = getattr(rec, group)[m.field].model_copy(update={"review_status": ReviewStatus.NOT_DOCUMENTED,
                                                             "final": FinalValue(), "na_source": None,
                                                             "review_note": "MASKED by scenario overlay"})
        out[m.instance] = rec.model_copy(update={group: {**getattr(rec, group), m.field: fr}})
    return out


def build_context(config: Configuration, cfg: dict | None = None, masks=None) -> EngineContext:
    cfg = cfg or load_config()
    release = cfg["firmware"]["release_tag"]
    if config.settings.firmware_release != release:
        raise EngineInputError(f"configuration firmware_release {config.settings.firmware_release!r} "
                               f"!= locked release {release!r}")
    table_path, lock_path = firmware_paths(cfg)
    fw = load_locked_table(table_path, lock_path, release)
    records = apply_masks(load_records(config, dir_for("catalog", cfg)), masks)
    return EngineContext(config, records, fw, load_params(cfg),
                         table_path, sha256_file(table_path))
