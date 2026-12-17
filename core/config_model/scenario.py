"""Scenario = base configuration + exactly ONE change (note 92 section 6, note 96; decisions M6-2).

Two-level reference finding (option A, M6-2): `primary_finding` = expected status of the targeted rule / assurance
instances (category target of the 10/10/5/5 design); `reference_finding` = expected aggregated configuration status.
`apply_change()` returns the changed configuration and the field masks (overlay; the catalog is never changed).
affected_components is required for Conflict scenarios before scenarios/LOCK.json is written (note 96 §7).
"""
from __future__ import annotations

import copy
from typing import Annotated, Any, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core.extraction.fields import ALL_FIELD_NAMES
from core.rules.status import RULE_ID_RE, Status

from .models import BATTERY, COMPONENT_REF_RE, INSTANCE_RE, Configuration, DataLink, Settings

StatusNoNA = Literal["Pass", "Change Required", "Unknown", "Conflict"]
SCENARIO_ID_RE = r"^(S(0[1-9]|[12]\d|30)|SX0[1-9])$"
BASES = ("REF", "REF_TEST", "REF_TEST_PM")
ITEM_RE = r"^(R([1-9]|1[0-2])|A[1-6])$"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_by_name=True, validate_by_alias=True,
                              serialize_by_alias=True)


class ReplaceComponent(_Strict):
    type: Literal["replace_component"]
    instance: str = Field(pattern=INSTANCE_RE)
    with_: str = Field(alias="with", pattern=COMPONENT_REF_RE)


class RemoveComponent(_Strict):
    type: Literal["remove_component"]
    instance: str = Field(pattern=INSTANCE_RE)


class AddLink(_Strict):
    type: Literal["add_link"]
    link: DataLink


class EditLink(_Strict):
    """`from` / `to` are merged into the existing endpoint; `harness` may be set or removed (null) (M6-2)."""
    type: Literal["edit_link"]
    link_id: str = Field(pattern=r"^L\d+$")
    set: dict[str, Any] = Field(min_length=1)

    @field_validator("set")
    @classmethod
    def _known_keys(cls, v: dict) -> dict:
        allowed = {"from", "to", "interface", "service", "baud", "harness"}
        unknown = set(v) - allowed
        if unknown:
            raise ValueError(f"edit_link can only set {sorted(allowed)}; got {sorted(unknown)}")
        return v


class EditSetting(_Strict):
    type: Literal["edit_setting"]
    key: str
    value: Any

    @field_validator("key")
    @classmethod
    def _known_setting(cls, v: str) -> str:
        if v not in Settings.model_fields:
            raise ValueError(f"unknown setting '{v}'")
        return v


class MaskField(_Strict):
    """Overlay (M6-2): the engine treats this field of this instance as not_documented; the catalog is unchanged."""
    type: Literal["mask_field"]
    instance: str = Field(pattern=INSTANCE_RE)
    field: str

    @field_validator("field")
    @classmethod
    def _known_field(cls, v: str) -> str:
        if v not in ALL_FIELD_NAMES:
            raise ValueError(f"unknown field '{v}'")
        return v


class MoveLoad(_Strict):
    """Move one load to another power rail (M6-2); the target rail is created if it does not exist."""
    type: Literal["move_load"]
    load: str = Field(pattern=INSTANCE_RE)
    to_source: str = Field(pattern=INSTANCE_RE)
    to_rail: Optional[str] = None


Change = Annotated[Union[ReplaceComponent, RemoveComponent, AddLink, EditLink, EditSetting, MaskField, MoveLoad],
                   Field(discriminator="type")]


class Mask(_Strict):
    instance: str = Field(pattern=INSTANCE_RE)
    field: str


class Target(_Strict):
    item: str = Field(pattern=ITEM_RE)
    instance: str = Field(min_length=1)


class PrimaryFinding(_Strict):
    """Expected status of the targeted instances (all the same status = the scenario's category)."""
    status: StatusNoNA
    targets: list[Target] = Field(min_length=1)
    rationale: str


class ReferenceFinding(_Strict):
    """Expected aggregated configuration status."""
    config_status: StatusNoNA
    triggering_rules: list[Annotated[str, Field(pattern=RULE_ID_RE)]] = Field(default_factory=list)
    rationale: str

    @model_validator(mode="after")
    def _rules_match_status(self):
        if self.config_status == Status.PASS.value and self.triggering_rules:
            raise ValueError("a Pass finding has no triggering rules")
        if self.config_status != Status.PASS.value and not self.triggering_rules:
            raise ValueError("a non-Pass finding needs at least one triggering rule")
        return self


class Scenario(_Strict):
    scenario_id: str = Field(pattern=SCENARIO_ID_RE)
    category_target: StatusNoNA
    base: Literal["REF", "REF_TEST", "REF_TEST_PM"] = "REF"
    change: Change
    description: str
    primary_finding: Optional[PrimaryFinding] = None
    reference_finding: ReferenceFinding
    side_effects: str = ""
    data_sources: str = ""
    affected_components: list[Annotated[str, Field(pattern=INSTANCE_RE)]] = Field(default_factory=list)
    affected_rationale: str = ""

    @model_validator(mode="after")
    def _primary_matches_category(self):
        if self.primary_finding is not None and self.primary_finding.status != self.category_target:
            raise ValueError(f"primary_finding.status {self.primary_finding.status!r} must equal category_target "
                             f"{self.category_target!r}")
        return self

    @property
    def synthetic(self) -> bool:
        return self.base != "REF"


class ChangeError(ValueError):
    pass


def base_path(base: str):
    """REF = scenarios/REF.json (real catalog); REF_TEST / REF_TEST_PM = synthetic bases of the SX set."""
    from core.paths import TOOL_ROOT
    return {"REF": TOOL_ROOT / "scenarios" / "REF.json",
            "REF_TEST": TOOL_ROOT / "tests" / "fixtures" / "phase_b" / "configurations" / "REF_TEST.json",
            "REF_TEST_PM": TOOL_ROOT / "scenarios" / "synthetic" / "REF_TEST_PM.json"}[base]


def load_base(base: str) -> Configuration:
    from core.io import load_model
    return load_model(Configuration, base_path(base))


def _drop_empty_rails(d: dict) -> None:
    d["power_links"] = [p for p in d["power_links"] if p["loads"]]


def apply_change(base: Configuration, scenario: Scenario) -> tuple[Configuration, list[Mask]]:
    """The base configuration with the scenario's single change, and the masks (overlay) to apply in the engine."""
    d = copy.deepcopy(base.model_dump(mode="json", by_alias=True, exclude_none=False))
    d["config_id"] = scenario.scenario_id
    d["description"] = scenario.description
    ch = scenario.change
    names = {c["instance"] for c in d["components"]}
    masks: list[Mask] = []

    def need(instance: str) -> None:
        if instance not in names:
            raise ChangeError(f"{scenario.scenario_id}: instance {instance} not in base {scenario.base}")

    if isinstance(ch, ReplaceComponent):
        need(ch.instance)
        for c in d["components"]:
            if c["instance"] == ch.instance:
                c["component"] = ch.with_
    elif isinstance(ch, RemoveComponent):
        need(ch.instance)
        d["components"] = [c for c in d["components"] if c["instance"] != ch.instance]
        d["data_links"] = [l for l in d["data_links"]
                           if ch.instance not in (l["from"]["instance"], l["to"]["instance"])]
        d["power_links"] = [dict(p, loads=[x for x in p["loads"] if x != ch.instance])
                            for p in d["power_links"] if p["source"] != ch.instance]
        _drop_empty_rails(d)
    elif isinstance(ch, AddLink):
        if any(l["id"] == ch.link.id for l in d["data_links"]):
            raise ChangeError(f"{scenario.scenario_id}: link {ch.link.id} already exists")
        d["data_links"].append(ch.link.model_dump(mode="json", by_alias=True))
    elif isinstance(ch, EditLink):
        link = next((l for l in d["data_links"] if l["id"] == ch.link_id), None)
        if link is None:
            raise ChangeError(f"{scenario.scenario_id}: link {ch.link_id} not in base {scenario.base}")
        for key, value in ch.set.items():
            if key in ("from", "to"):
                if not isinstance(value, dict):
                    raise ChangeError(f"{scenario.scenario_id}: edit_link {key} must be an object")
                link[key] = {**link[key], **value}
            else:
                link[key] = value
    elif isinstance(ch, EditSetting):
        d["settings"][ch.key] = ch.value
    elif isinstance(ch, MaskField):
        need(ch.instance)
        masks.append(Mask(instance=ch.instance, field=ch.field))
    elif isinstance(ch, MoveLoad):
        need(ch.load)
        if ch.to_source != BATTERY:
            need(ch.to_source)
        if ch.load == ch.to_source:
            raise ChangeError(f"{scenario.scenario_id}: {ch.load} cannot power itself")
        if not any(ch.load in p["loads"] for p in d["power_links"]):
            raise ChangeError(f"{scenario.scenario_id}: {ch.load} is not a load of any power link")
        for p in d["power_links"]:
            p["loads"] = [x for x in p["loads"] if x != ch.load]
        target = next((p for p in d["power_links"] if p["source"] == ch.to_source and p.get("rail") == ch.to_rail),
                      None)
        if target is None:
            d["power_links"].append({"source": ch.to_source, "rail": ch.to_rail, "loads": [ch.load]})
        else:
            target["loads"].append(ch.load)
        _drop_empty_rails(d)
    else:  # pragma: no cover
        raise ChangeError(f"unknown change {ch!r}")
    try:
        return Configuration.model_validate(d), masks
    except Exception as e:  # noqa: BLE001
        raise ChangeError(f"{scenario.scenario_id}: changed configuration is invalid: {e}") from e
