"""Configuration builder logic (Streamlit page app/views/builder.py; decision BUILDER-1, 2026-12-01).

Form rows <-> Configuration, Graphviz DOT of the plan, and saving to data/configurations/ only (never scenarios/,
never overwriting). Templates are configurations in data/configurations/ and the reference configuration
scenarios/REF.json; scenario files (S01–S30, SX…) are never listed or read here, because they hold the expected
results of the blind evaluation.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from pydantic import ValidationError

from core.catalog.models import REF_RE
from core.hashing import sha256_file
from core.io import dump_json_text
from core.paths import TOOL_ROOT, dir_for, load_config

from .models import BATTERY, Configuration

RESERVED_ID = re.compile(r"^(REF|REF_TEST|REF_TEST_PM|S\d{2}|SX\d{2})$", re.IGNORECASE)
LINK_COLS = ["id", "from_instance", "from_port", "from_connector", "to_instance", "to_port", "to_connector",
             "interface", "service", "baud", "harness_end_a", "harness_end_b", "harness_description",
             "harness_source_component", "harness_source_page", "harness_assumption"]


class BuilderError(ValueError):
    pass


def approved_refs(cfg: dict | None = None) -> dict[str, str]:
    """Approved catalog refs -> component type (all versions; the engine uses the latest approved one)."""
    out = {}
    for p in sorted(dir_for("catalog", cfg).glob("*@v*.json")):
        if not REF_RE.match(p.stem):
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if d.get("review", {}).get("approved"):
            out[p.stem] = d.get("component_type", "?")
    return out


DISPLAY_NAMES = {
    "bec_hobbywing_ubec_5a": "Hobbywing UBEC 5A", "bec_matek_bec12s_pro": "Matek BEC12S-PRO",
    "bec_pololu_d24v10f5": "Pololu D24V10F5 (5 V, 1 A)", "fc_cubeblack": "Hex Cube Black",
    "fc_matek_f411wse": "Matek F411-WSE", "fc_pixhawk6c": "Holybro Pixhawk 6C",
    "fc_speedybee_f405wing": "SpeedyBee F405 Wing", "gnss_holybro_dronecan_m9n": "Holybro DroneCAN M9N",
    "gnss_holybro_m10": "Holybro M10 GPS", "pm_holybro_pm02_v3": "Holybro PM02 V3",
    "pm_holybro_pm02d": "Holybro PM02D", "rx_flysky_fsia6b": "FlySky FS-iA6B", "rx_frsky_x8r": "FrSky X8R",
    "rx_radiomaster_rp1": "RadioMaster RP1", "tel_holybro_sik_v3": "Holybro SiK Telemetry Radio V3",
    "tel_rfd900": "RFDesign RFD900",
}


def catalog_choices(cfg: dict | None = None) -> tuple[dict[str, dict], bool]:
    """Selectable catalog refs -> {type, name, version, label}, and whether they come from the catalog lock.

    With a catalog lock (catalog_lock/LOCK.json) only the locked version of each component is offered; superseded
    versions are not. Without a lock (e.g. a sandbox) every approved version is offered and the page says so."""
    from core.catalog.lock import CatalogLockError, load_lock
    try:
        lock = load_lock(cfg)
    except CatalogLockError:
        lock = None
    if lock is not None:
        entries = {e["ref"]: e["component_type"] for e in lock["components"].values()}
    else:
        entries = approved_refs(cfg)
    out = {}
    cat = dir_for("catalog", cfg)
    for ref, ctype in sorted(entries.items()):
        cid, ver = REF_RE.match(ref).groups()
        name = DISPLAY_NAMES.get(cid)
        if name is None:
            try:
                d = json.loads((cat / f"{ref}.json").read_text(encoding="utf-8"))
                name = f"{d.get('manufacturer', '')} {d.get('product', '')}".strip() or cid
            except (OSError, ValueError):
                name = cid
        out[ref] = {"type": ctype, "name": name, "version": int(ver), "label": f"{name} — {ref}"}
    return out, lock is not None


def unlisted_refs(c: Configuration, choices: dict[str, dict]) -> list[str]:
    """'<instance>: <ref>' for components whose ref is not selectable (not the locked version)."""
    return [f"{x.instance}: {x.component}" for x in c.components if x.component not in choices]


def templates(cfg: dict | None = None) -> dict[str, Path]:
    """Starting points: configurations in data/configurations/ and scenarios/REF.json. No scenario file."""
    out = {f"configurations/{p.name}": p for p in sorted(dir_for("configurations", cfg).glob("*.json"))}
    ref = TOOL_ROOT / "scenarios" / "REF.json"
    if ref.exists():
        out["scenarios/REF.json (reference, read-only template)"] = ref
    return out


def _blank(v) -> bool:
    return v is None or (isinstance(v, float) and v != v) or (isinstance(v, str) and not v.strip())


def _s(v):
    return None if _blank(v) else str(v).strip()


def rows_from_config(c: Configuration) -> tuple[list[dict], list[dict], list[dict]]:
    comps = [{"instance": x.instance, "component": x.component} for x in c.components]
    links = []
    for l in c.data_links:
        h = l.harness
        links.append({"id": l.id, "from_instance": l.from_.instance, "from_port": l.from_.port,
                      "from_connector": l.from_.connector or "", "to_instance": l.to.instance, "to_port": l.to.port,
                      "to_connector": l.to.connector or "", "interface": l.interface, "service": l.service,
                      "baud": l.baud, "harness_end_a": h.ends[0] if h else "", "harness_end_b": h.ends[1] if h else "",
                      "harness_description": h.description if h else "",
                      "harness_source_component": h.source.component if h and h.source else "",
                      "harness_source_page": h.source.page if h and h.source else None,
                      "harness_assumption": bool(h and h.assumption)})
    power = [{"source": p.source, "rail": p.rail or "", "loads": ", ".join(p.loads)} for p in c.power_links]
    return comps, links, power


def config_from_rows(config_id: str, description: str, comps: list[dict], links: list[dict], power: list[dict],
                     settings: dict) -> Configuration:
    """Build and validate; raises BuilderError with readable messages."""
    d = {"config_id": (config_id or "").strip(), "description": description or "",
         "components": [{"instance": _s(r.get("instance")), "component": _s(r.get("component"))}
                        for r in comps if not (_blank(r.get("instance")) and _blank(r.get("component")))],
         "data_links": [], "power_links": [], "settings": settings}
    for r in links:
        if all(_blank(r.get(k)) for k in ("id", "from_instance", "to_instance")):
            continue
        link = {"id": _s(r.get("id")),
                "from": {"instance": _s(r.get("from_instance")), "port": _s(r.get("from_port")),
                         "connector": _s(r.get("from_connector"))},
                "to": {"instance": _s(r.get("to_instance")), "port": _s(r.get("to_port")),
                       "connector": _s(r.get("to_connector"))},
                "interface": _s(r.get("interface")), "service": _s(r.get("service")),
                "baud": None if _blank(r.get("baud")) else int(float(r["baud"]))}
        if not (_blank(r.get("harness_end_a")) and _blank(r.get("harness_end_b"))):
            h = {"ends": [_s(r.get("harness_end_a")), _s(r.get("harness_end_b"))],
                 "description": _s(r.get("harness_description")) or ""}
            if not _blank(r.get("harness_source_component")):
                h["source"] = {"component": _s(r.get("harness_source_component")),
                               "page": int(float(r.get("harness_source_page") or 0))}
            if bool(r.get("harness_assumption")):
                h["assumption"] = True
            link["harness"] = h
        d["data_links"].append(link)
    for r in power:
        if _blank(r.get("source")) and _blank(r.get("loads")):
            continue
        d["power_links"].append({"source": _s(r.get("source")), "rail": _s(r.get("rail")),
                                 "loads": [x.strip() for x in str(r.get("loads") or "").split(",") if x.strip()]})
    try:
        return Configuration.model_validate(d)
    except ValidationError as e:
        raise BuilderError("; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors())) from None


def _q(s: str) -> str:
    return '"' + str(s).replace('"', r'\"') + '"'


def to_dot(c: Configuration, types: dict[str, str] | None = None) -> str:
    """Graphviz DOT: components (boxes), battery, data links (solid, labelled), power (dashed, red)."""
    types = types or {}
    L = ["digraph configuration {", "  rankdir=LR;", '  node [shape=box, style="rounded", fontname="Helvetica"];',
         '  edge [fontname="Helvetica", fontsize=10];']
    if any(p.source == BATTERY for p in c.power_links):
        L.append(f'  {_q(BATTERY)} [shape=cylinder, label="BATTERY\\n{c.settings.battery_cells or "?"} S"];')
    for x in c.components:
        L.append(f"  {_q(x.instance)} [label={_q(x.instance + chr(10) + x.component + chr(10) + types.get(x.component, ''))}];")
    for l in c.data_links:
        lab = f"{l.id}: {l.interface} {l.service}" + (f" {l.baud}" if l.baud else "") + \
              f"\\n{l.from_.port} -> {l.to.port}" + (" (harness)" if l.harness else "")
        L.append(f'  {_q(l.from_.instance)} -> {_q(l.to.instance)} [label={_q(lab)}, dir=both, arrowhead=none, '
                 f'arrowtail=none];')
    for p in c.power_links:
        for load in p.loads:
            lab = p.rail or ""
            L.append(f'  {_q(p.source)} -> {_q(load)} [style=dashed, color="#c0392b", fontcolor="#c0392b", '
                     f'label={_q(lab)}];')
    L.append("}")
    return "\n".join(L) + "\n"


def save_configuration(c: Configuration, cfg: dict | None = None) -> tuple[Path, str]:
    """Write data/configurations/<config_id>.json (never overwrites; scenario/REF ids refused). Returns path, SHA-256."""
    cfg = cfg or load_config()
    if RESERVED_ID.match(c.config_id):
        raise BuilderError(f"config_id {c.config_id!r} is reserved for the reference / scenario files; choose another")
    folder = dir_for("configurations", cfg)
    path = (folder / f"{c.config_id}.json").resolve()
    if path.parent != folder.resolve():
        raise BuilderError("configurations are saved only in data/configurations/")
    try:
        with path.open("x", encoding="utf-8", newline="\n") as fh:
            fh.write(dump_json_text(c.model_dump(mode="json", by_alias=True, exclude_none=True)))
    except FileExistsError:
        raise BuilderError(f"{path.name} already exists in data/configurations/ (never overwritten); "
                           "choose another config_id") from None
    return path, sha256_file(path)
