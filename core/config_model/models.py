"""Configuration: input of Phase B (note 92 section 3).

Checks that need other files (service names in the firmware table, firmware
release equal to config.json, components present in the catalog) run in the
engine, not here.
"""
from __future__ import annotations

from collections import Counter
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

INSTANCE_RE = r"^[A-Z][A-Z0-9_]*$"
COMPONENT_REF_RE = r"^[a-z0-9][a-z0-9_]*@v[1-9]\d*$"
BATTERY = "BATTERY"

Interface = Literal["UART", "CAN", "I2C", "SPI", "PWM", "RCIN", "USB", "ANALOG"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_by_name=True, validate_by_alias=True,
                              serialize_by_alias=True)


class ComponentRef(_Strict):
    instance: str = Field(pattern=INSTANCE_RE)
    component: str = Field(pattern=COMPONENT_REF_RE)


class Endpoint(_Strict):
    instance: str = Field(pattern=INSTANCE_RE)
    port: str
    connector: Optional[str] = None


class HarnessSource(_Strict):
    """Where the harness is documented (D13). Whether the page really shows it is checked when the scenario is
    written, not by the engine (the engine reads no PDFs)."""
    component: str = Field(pattern=r"^[a-z0-9][a-z0-9_]*$")
    page: int = Field(ge=1)
    evidence: Optional[str] = None


class Harness(_Strict):
    """A cable declared in the connection plan between two different connectors (D13): R1 may Pass with it."""
    ends: tuple[str, str]
    description: str = Field(min_length=5)
    source: Optional[HarnessSource] = None
    assumption: bool = False

    @model_validator(mode="after")
    def _source_xor_assumption(self):
        if (self.source is not None) == self.assumption:
            raise ValueError("harness needs exactly one of: a source (component + page) or assumption = true")
        return self


class DataLink(_Strict):
    id: str = Field(pattern=r"^L\d+$")
    from_: Endpoint = Field(alias="from")
    to: Endpoint
    interface: Interface
    service: str = Field(pattern=r"^[A-Z][A-Z0-9_]*$")
    baud: Optional[int] = Field(None, gt=0)
    harness: Optional[Harness] = None


class PowerLink(_Strict):
    source: str = Field(pattern=INSTANCE_RE)
    rail: Optional[str] = None
    loads: list[str] = Field(min_length=1)


class Settings(_Strict):
    firmware_release: str
    battery_cells: Optional[int] = Field(None, ge=1)
    required_functions: list[str] = Field(default_factory=list)
    avionics_mass_allocation_g: Optional[float] = Field(None, gt=0)
    mission_temperature_c: Optional[tuple[float, float]] = None

    @model_validator(mode="after")
    def _temp_order(self):
        t = self.mission_temperature_c
        if t is not None and t[0] > t[1]:
            raise ValueError("mission_temperature_c must be [min, max]")
        return self


class Configuration(_Strict):
    config_id: str = Field(pattern=r"^[A-Za-z0-9_\-]+$")
    description: str = ""
    components: list[ComponentRef] = Field(min_length=1)
    data_links: list[DataLink] = Field(default_factory=list)
    power_links: list[PowerLink] = Field(default_factory=list)
    settings: Settings

    @model_validator(mode="after")
    def _references(self):
        errors = []
        names = [c.instance for c in self.components]
        dup = sorted(n for n, k in Counter(names).items() if k > 1)
        if dup:
            errors.append(f"duplicate instances {dup}")
        if BATTERY in names:
            errors.append("BATTERY is reserved for the battery source")
        known = set(names)
        dup_links = sorted(n for n, k in Counter(l.id for l in self.data_links).items() if k > 1)
        if dup_links:
            errors.append(f"duplicate link ids {dup_links}")
        for l in self.data_links:
            for end in (l.from_, l.to):
                if end.instance not in known:
                    errors.append(f"{l.id}: unknown instance {end.instance}")
            if l.from_.instance == l.to.instance:
                errors.append(f"{l.id}: link connects {l.from_.instance} to itself")
        rails = Counter((p.source, p.rail) for p in self.power_links)
        for (src, rail), k in rails.items():
            if k > 1:
                errors.append(f"power rail {src}.{rail} listed {k} times")
        for p in self.power_links:
            if p.source != BATTERY and p.source not in known:
                errors.append(f"power source {p.source} is not a component")
            for load in p.loads:
                if load == BATTERY or load not in known:
                    errors.append(f"power load {load} is not a component")
                if load == p.source:
                    errors.append(f"{p.source} cannot power itself")
        if any(p.source == BATTERY for p in self.power_links) and self.settings.battery_cells is None:
            errors.append("settings.battery_cells is required when BATTERY is a source")
        if errors:
            raise ValueError("; ".join(errors))
        return self

    def instance(self, name: str) -> ComponentRef:
        return next(c for c in self.components if c.instance == name)
