"""Firmware reference table (note 92 section 4) for ONE fixed ArduPilot release.

Every row names its source file at the release tag and commit, so the table can
be audited. A table is usable for evaluation only when status == "locked" and its
file hash matches firmware_ref/LOCK.json (see loader.py).
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, model_validator

SERVICE_RE = r"^[A-Z][A-Z0-9_]*$"
Interface = Literal["UART", "CAN", "I2C", "SPI", "PWM", "RCIN", "USB", "ANALOG"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SourceRef(_Strict):
    file: str
    tag: str
    commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    lines: Optional[str] = None
    local_copy: Optional[str] = None
    accessed: dt.date


class DocRef(_Strict):
    """ArduPilot documentation page used as a source (not a repository file, so not a SourceRef)."""
    url: str = Field(pattern=r"^https://ardupilot\.org/")
    title: str
    accessed: dt.date
    quote: str


class BatteryInput(_Strict):
    """Analog battery monitor input of a board (hwdef ADC lines + analog pin numbers). Port name = BATT<n>."""
    port: str = Field(pattern=r"^BATT\d$")
    voltage_sens: Optional[str] = None
    current_sens: Optional[str] = None
    volt_pin: Optional[int] = None
    curr_pin: Optional[int] = None
    note: str = ""


class SerialPort(_Strict):
    port: str = Field(pattern=r"^SERIAL\d+$")
    label: Optional[str] = None
    interface: Literal["UART", "USB"]
    usable: bool
    hw_uart: Optional[str] = None
    default_service: Optional[str] = Field(None, pattern=SERVICE_RE)
    note: str = ""


class Board(_Strict):
    target: Optional[str] = None
    target_in_release: bool
    serial_ports: list[SerialPort] = Field(default_factory=list)
    can_ports: int = Field(0, ge=0)
    i2c_ports: int = Field(0, ge=0)
    services_excluded: list[str] = Field(default_factory=list)
    battery_inputs: list[BatteryInput] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    sources: list[SourceRef] = Field(min_length=1)


class ServiceSetting(_Strict):
    param: str
    value: Union[int, str]


class Service(_Strict):
    supported: bool
    interfaces: list[Interface] = Field(min_length=1)
    settings: list[ServiceSetting] = Field(default_factory=list)
    exclusive_port: bool
    sources: list[SourceRef] = Field(min_length=1)
    docs: list[DocRef] = Field(default_factory=list)
    note: str = ""


class PeripheralDriver(_Strict):
    """Driver support in the release for one driver / protocol family (e.g. UBLOX, RC_SBUS).

    Keyed by family, not by catalog component (M1-FW4): `services` are the table services this driver
    serves. Which family a component uses is decided in catalog review (M2)."""
    services: list[str] = Field(min_length=1)
    driver_in_release: bool
    drivers: list[str] = Field(default_factory=list)
    sources: list[SourceRef] = Field(min_length=1)
    note: str = ""


class FirmwareTable(_Strict):
    firmware: Literal["ArduPilot"]
    release_tag: str
    release_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    release_date: dt.date
    commit_date: dt.date
    compiled_by: str
    compiled_on: dt.date
    status: Literal["draft", "locked"] = "draft"
    table_version: int = Field(1, ge=1)
    notes: list[str] = Field(default_factory=list)
    boards: dict[str, Board] = Field(default_factory=dict)
    services: dict[str, Service] = Field(default_factory=dict)
    peripheral_drivers: dict[str, PeripheralDriver] = Field(default_factory=dict)

    def _all_sources(self):
        for b in self.boards.values():
            yield from b.sources
        for s in self.services.values():
            yield from s.sources
        for p in self.peripheral_drivers.values():
            yield from p.sources

    @model_validator(mode="after")
    def _consistency(self):
        errors = []
        if self.commit_date > self.release_date:
            errors.append("commit_date is after release_date")
        bad_keys = [k for k in self.services if not re.match(SERVICE_RE, k)]
        if bad_keys:
            errors.append(f"service names must be UPPER_CASE: {bad_keys}")
        for src in self._all_sources():
            if src.tag != self.release_tag or src.commit != self.release_commit:
                errors.append(f"source {src.file} is not from {self.release_tag} @ {self.release_commit[:10]}")
        bad_pd = [k for k in self.peripheral_drivers if not re.match(SERVICE_RE, k)]
        if bad_pd:
            errors.append(f"peripheral driver families must be UPPER_CASE: {bad_pd}")
        for name, p in self.peripheral_drivers.items():
            for svc in p.services:
                if svc not in self.services:
                    errors.append(f"peripheral {name}: service {svc} not in services")
        for bname, b in self.boards.items():
            if b.target_in_release and not b.target:
                errors.append(f"board {bname}: target_in_release needs a target name")
            if not b.target_in_release and b.serial_ports:
                errors.append(f"board {bname}: no target in release, so no serial ports can be listed")
            for svc in b.services_excluded:
                if svc not in self.services:
                    errors.append(f"board {bname}: excluded service {svc} not in services")
            batt = [bi.port for bi in b.battery_inputs]
            if len(batt) != len(set(batt)):
                errors.append(f"board {bname}: duplicate battery inputs")
            if batt and not b.target_in_release:
                errors.append(f"board {bname}: no target in release, so no battery inputs can be listed")
            ports = [sp.port for sp in b.serial_ports]
            if len(ports) != len(set(ports)):
                errors.append(f"board {bname}: duplicate serial ports")
            for sp in b.serial_ports:
                if sp.default_service and sp.default_service not in self.services:
                    errors.append(f"board {bname} {sp.port}: default_service {sp.default_service} not in services")
        if errors:
            raise ValueError("; ".join(errors))
        return self
