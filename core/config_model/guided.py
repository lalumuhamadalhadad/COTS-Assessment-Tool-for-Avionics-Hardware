"""Guided mode of the configuration builder (decision UI-2): one card per role, one link per peripheral, one
"powered from" choice per load.

The guided state is turned into form rows and built with builder.config_from_rows, so the output is the same
Configuration schema (and, for the same configuration, the same SHA-256) as the table builder. Canonical order:
components FC, GPS1, TEL1, RX1, BEC1; links GPS1, TEL1, RX1; power sources BATTERY, BEC1, FC (loads in role order).
A configuration that does not fit the roles (other instance names, extra components, more than one link per
peripheral) is refused by state_from_config: use the table builder for it.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from core.catalog.models import CatalogRecord, usable_value
from core.paths import dir_for

from . import builder as B
from .models import BATTERY, Configuration


@dataclass(frozen=True)
class Role:
    instance: str
    title: str
    types: tuple[str, ...]
    interface: str | None = None
    service: str | None = None
    periph_port: str | None = None


ROLES = (
    Role("FC", "Flight controller", ("flight_controller",)),
    Role("GPS1", "GNSS", ("gnss",), "UART", "GPS_UART", "UART"),
    Role("TEL1", "Telemetry", ("telemetry_radio",), "UART", "MAVLINK2", "UART"),
    Role("RX1", "RC receiver", ("rc_receiver",), "RCIN", "RCIN_SBUS", "SBUS"),
    Role("BEC1", "Power (BEC / power module)", ("bec", "power_module")),
)
INSTANCES = tuple(r.instance for r in ROLES)
PERIPHERALS = ("GPS1", "TEL1", "RX1")
LOADS = INSTANCES
DEFAULT_FC_RAIL, DEFAULT_BEC_RAIL = "BEC_5V", "OUT"
NOT_POWERED = "(not powered)"
LINK_KEYS = ("id", "fc_port", "fc_connector", "periph_port", "periph_connector", "interface", "service", "baud",
             "harness_end_a", "harness_end_b", "harness_description", "harness_source_component",
             "harness_source_page", "harness_assumption")


class GuidedError(ValueError):
    pass


def _record(ref: str, cfg: dict | None = None) -> CatalogRecord | None:
    p = dir_for("catalog", cfg) / f"{ref}.json"
    try:
        return CatalogRecord.model_validate(json.loads(p.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None


def choices(role: Role, refs: dict[str, str]) -> list[str]:
    """Approved catalog refs whose component type fits the role."""
    return sorted(r for r, t in refs.items() if t in role.types)


def catalog_connectors(ref: str | None, cfg: dict | None = None) -> list[str]:
    """connector_types of the record as a list (empty when not documented)."""
    rec = _record(ref, cfg) if ref else None
    if rec is None:
        return []
    lk = usable_value(rec, "connector_types")
    if lk.kind != "value" or not lk.value:
        return []
    v = lk.value
    items = v if isinstance(v, list) else str(v).split(";")
    return [s.strip() for s in items if str(s).strip()]


def catalog_baud(ref: str | None, cfg: dict | None = None) -> int | None:
    rec = _record(ref, cfg) if ref else None
    if rec is None:
        return None
    lk = usable_value(rec, "default_baud_rate")
    try:
        return int(float(str(lk.value).split("..")[0])) if lk.kind == "value" else None
    except ValueError:
        return None


def fc_ports(fc_ref: str | None, fw) -> list[tuple[str, str]]:
    """(port, label) of the FC from the locked firmware table: serial ports (usable or not, labelled), RCIN,
    external I2C / CAN buses and analog battery inputs. Empty when the board is not in the table."""
    if not fc_ref:
        return []
    board = fw.boards.get(fc_ref.split("@")[0])
    if board is None:
        return []
    out = []
    for sp in board.serial_ports:
        lab = sp.port + (f" ({sp.label})" if sp.label else "") + ("" if sp.usable else " — not usable")
        if sp.note and not sp.usable:
            lab += f": {sp.note}"
        out.append((sp.port, lab))
    out.append(("RCIN", "RCIN (RC input)"))
    out += [(f"I2C{i}", f"I2C{i}") for i in range(1, board.i2c_ports + 1)]
    out += [(f"CAN{i}", f"CAN{i}") for i in range(1, board.can_ports + 1)]
    out += [(b.port, f"{b.port} (analog battery input)") for b in board.battery_inputs]
    return out


def power_options(load: str, roles: dict[str, str | None], fc_rail: str, bec_rail: str) -> list[str]:
    opts = [BATTERY]
    if roles.get("BEC1") and load != "BEC1":
        opts.append(f"BEC1.{bec_rail}")
    if roles.get("FC") and load != "FC":
        opts.append(f"FC.{fc_rail}")
    return opts + [NOT_POWERED]


def connectors_differ(link: dict) -> bool:
    a, b = (link.get("fc_connector") or "").strip(), (link.get("periph_connector") or "").strip()
    return bool(a and b and a.upper() != b.upper())


def default_link(role: Role, idx: int, ref: str | None, cfg: dict | None = None) -> dict:
    conns = catalog_connectors(ref, cfg)
    return {"id": f"L{idx}", "fc_port": None, "fc_connector": "", "periph_port": role.periph_port,
            "periph_connector": conns[0] if conns else "", "interface": role.interface, "service": role.service,
            "baud": catalog_baud(ref, cfg) if role.interface == "UART" else None,
            "harness_end_a": "", "harness_end_b": "", "harness_description": "", "harness_source_component": "",
            "harness_source_page": None, "harness_assumption": False}


def default_power(load: str) -> str:
    return {"FC": BATTERY, "BEC1": BATTERY}.get(load, f"FC.{DEFAULT_FC_RAIL}")


def empty_state(settings: dict) -> dict:
    return {"config_id": "", "description": "", "roles": {i: None for i in INSTANCES}, "links": {},
            "power": {}, "fc_rail": DEFAULT_FC_RAIL, "bec_rail": DEFAULT_BEC_RAIL, "settings": dict(settings)}


def state_from_config(c: Configuration) -> dict:
    """Guided state of a configuration that fits the roles; GuidedError otherwise."""
    insts = [x.instance for x in c.components]
    extra = [i for i in insts if i not in INSTANCES]
    if extra:
        raise GuidedError(f"instances {extra} do not fit the guided roles {list(INSTANCES)}; use the table builder")
    roles = {i: None for i in INSTANCES}
    roles.update({x.instance: x.component for x in c.components})
    links = {}
    for l in c.data_links:
        if l.from_.instance == "FC" and l.to.instance in PERIPHERALS:
            fc, per = l.from_, l.to
        else:
            raise GuidedError(f"link {l.id} is not FC -> peripheral; use the table builder")
        if per.instance in links:
            raise GuidedError(f"more than one link to {per.instance}; use the table builder")
        h = l.harness
        links[per.instance] = {
            "id": l.id, "fc_port": fc.port, "fc_connector": fc.connector or "", "periph_port": per.port,
            "periph_connector": per.connector or "", "interface": l.interface, "service": l.service, "baud": l.baud,
            "harness_end_a": h.ends[0] if h else "", "harness_end_b": h.ends[1] if h else "",
            "harness_description": h.description if h else "",
            "harness_source_component": h.source.component if h and h.source else "",
            "harness_source_page": h.source.page if h and h.source else None,
            "harness_assumption": bool(h and h.assumption)}
    fc_rail, bec_rail, power = DEFAULT_FC_RAIL, DEFAULT_BEC_RAIL, {}
    for p in c.power_links:
        if p.source not in (BATTERY, "FC", "BEC1"):
            raise GuidedError(f"power source {p.source} does not fit the guided roles; use the table builder")
        if p.source == "FC":
            fc_rail = p.rail or ""
        elif p.source == "BEC1":
            bec_rail = p.rail or ""
        for load in p.loads:
            power[load] = BATTERY if p.source == BATTERY else f"{p.source}.{p.rail}" if p.rail else p.source
    s = c.settings
    return {"config_id": c.config_id, "description": c.description, "roles": roles, "links": links,
            "power": {i: power.get(i, NOT_POWERED) for i in INSTANCES if roles[i]},
            "fc_rail": fc_rail, "bec_rail": bec_rail,
            "settings": {"firmware_release": s.firmware_release, "battery_cells": s.battery_cells,
                         "required_functions": list(s.required_functions),
                         "avionics_mass_allocation_g": s.avionics_mass_allocation_g,
                         "mission_temperature_c": list(s.mission_temperature_c) if s.mission_temperature_c else None}}


def to_rows(state: dict) -> tuple[list[dict], list[dict], list[dict]]:
    """Guided state -> (components, links, power) rows of the table builder, in the canonical order."""
    roles = state["roles"]
    comps = [{"instance": i, "component": roles[i]} for i in INSTANCES if roles.get(i)]
    links = []
    for i in PERIPHERALS:
        l = state["links"].get(i)
        if not (roles.get(i) and roles.get("FC") and l):
            continue
        keep_h = connectors_differ(l)
        links.append({"id": l["id"], "from_instance": "FC", "from_port": l["fc_port"],
                      "from_connector": l["fc_connector"], "to_instance": i, "to_port": l["periph_port"],
                      "to_connector": l["periph_connector"], "interface": l["interface"], "service": l["service"],
                      "baud": l["baud"],
                      **{k: (l[k] if keep_h else B_EMPTY[k]) for k in B_EMPTY}})
    groups: dict[tuple[str, str | None], list[str]] = {}
    for src in (BATTERY, "BEC1", "FC"):
        for load in LOADS:
            choice = state["power"].get(load) if roles.get(load) else None
            if not choice or choice == NOT_POWERED:
                continue
            s, _, rail = choice.partition(".")
            if s == src:
                groups.setdefault((s, rail or None), []).append(load)
    power = [{"source": s, "rail": r or "", "loads": ", ".join(ls)} for (s, r), ls in groups.items()]
    return comps, links, power


B_EMPTY = {"harness_end_a": "", "harness_end_b": "", "harness_description": "", "harness_source_component": "",
           "harness_source_page": None, "harness_assumption": False}


def to_config(state: dict) -> Configuration:
    """Build and validate through the table builder (same schema, same errors)."""
    comps, links, power = to_rows(state)
    return B.config_from_rows(state["config_id"], state["description"], comps, links, power, state["settings"])
