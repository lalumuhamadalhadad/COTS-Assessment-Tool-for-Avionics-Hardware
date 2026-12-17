"""Configuration builder (decision BUILDER-1, 2026-12-01): form -> validated JSON in data/configurations/ -> SHA-256 ->
Run assessment, with a Graphviz diagram of the plan. Logic in core/config_model/builder.py.

Never writes outside data/configurations/, never overwrites, never lists or reads scenario files (S01–S30, SX…):
they hold the expected results of the blind evaluation. Templates: data/configurations/*.json and scenarios/REF.json.
"""
from __future__ import annotations

from typing import get_args

import pandas as pd
import streamlit as st
from ui.builder_common import diagram_save_run
from ui.mode_banner import mode_banner

from core.config_model import builder as B
from core.config_model.models import Configuration, Interface
from core.firmware.loader import FirmwareNotLocked, load_locked_table
from core.io import load_model
from core.paths import FirmwareOverrideRefused, firmware_paths, load_config
from core.rules.vocab import FUNCTIONS

mode_banner()
st.title("Configuration builder")
st.caption("Phase B · build a configuration, save it to data/configurations/, run the deterministic engine")

cfg = load_config()
ss = st.session_state
choices, from_lock = B.catalog_choices(cfg)
refs = {r: i["type"] for r, i in choices.items()}
try:
    tpath, lpath = firmware_paths(cfg)
    services = sorted(load_locked_table(tpath, lpath, cfg["firmware"]["release_tag"]).services)
except (FirmwareNotLocked, FirmwareOverrideRefused, FileNotFoundError) as e:
    st.error(f"Firmware table not usable: {e}")
    st.stop()

EMPTY = {"config_id": "", "description": "", "comps": [], "links": [], "power": [],
         "settings": {"battery_cells": 4, "required_functions": ["flight_control", "navigation", "telemetry",
                                                                 "rc_input", "power"],
                      "avionics_mass_allocation_g": 1000.0, "mission_temperature_c": [-10.0, 45.0]}}
if "bld" not in ss:
    ss.bld, ss.bld_ver = dict(EMPTY), 0

with st.sidebar:
    st.markdown("**Start from**")
    tmpl = B.templates(cfg)
    choice = st.selectbox("Template", ["(empty)"] + list(tmpl))
    if st.button("Load template"):
        if choice == "(empty)":
            ss.bld = dict(EMPTY)
        else:
            c = load_model(Configuration, tmpl[choice])
            comps, links, power = B.rows_from_config(c)
            s = c.settings
            ss.bld = {"config_id": "", "description": c.description, "comps": comps, "links": links, "power": power,
                      "settings": {"battery_cells": s.battery_cells or 4,
                                   "required_functions": list(s.required_functions),
                                   "avionics_mass_allocation_g": s.avionics_mass_allocation_g or 1000.0,
                                   "mission_temperature_c": list(s.mission_temperature_c or (-10.0, 45.0))}}
        ss.bld_ver += 1
        ss.pop("bld_saved", None)
        ss.pop("bld_report", None)
        st.rerun()

b, v = ss.bld, ss.bld_ver
c1, c2 = st.columns([1, 2])
config_id = c1.text_input("config_id (file name)", value=b["config_id"], key=f"cid_{v}",
                          help="letters, digits, _ and -; REF / S01–S30 / SX… are reserved")
description = c2.text_input("Description", value=b["description"], key=f"desc_{v}")

st.markdown("**Components** (approved catalog records; the engine uses the latest approved version)")
comps = st.data_editor(pd.DataFrame(b["comps"], columns=["instance", "component"]), num_rows="dynamic",
                       hide_index=True, width="stretch", key=f"comps_{v}",
                       column_config={"component": st.column_config.SelectboxColumn(
                           options=sorted(refs), format_func=lambda r: choices[r]["label"] if r in choices else r,
                           width="large")})
st.caption("Only the locked catalog versions (catalog_lock/LOCK.json) are offered." if from_lock else
           "The catalog is not locked: every approved version is offered.")
st.markdown("**Data links** (harness: both ends + description, and a source page or 'assumption')")
links = st.data_editor(pd.DataFrame(b["links"], columns=B.LINK_COLS), num_rows="dynamic", hide_index=True,
                       width="stretch", key=f"links_{v}",
                       column_config={"interface": st.column_config.SelectboxColumn(options=list(get_args(Interface))),
                                      "service": st.column_config.SelectboxColumn(options=services),
                                      "baud": st.column_config.NumberColumn(min_value=1, step=1),
                                      "harness_source_page": st.column_config.NumberColumn(min_value=1, step=1),
                                      "harness_assumption": st.column_config.CheckboxColumn()})
st.markdown("**Power links** (source = instance or BATTERY; loads separated by commas)")
power = st.data_editor(pd.DataFrame(b["power"], columns=["source", "rail", "loads"]), num_rows="dynamic",
                       hide_index=True, width="stretch", key=f"power_{v}")

st.markdown("**Settings**")
s1, s2, s3, s4 = st.columns(4)
s = b["settings"]
cells = s1.number_input("Battery cells (S)", min_value=1, max_value=14, value=int(s["battery_cells"]), key=f"cells_{v}")
alloc = s2.number_input("Avionics mass allocation (g)", min_value=1.0, value=float(s["avionics_mass_allocation_g"]),
                        key=f"alloc_{v}")
tmin = s3.number_input("Mission temperature min (°C)", value=float(s["mission_temperature_c"][0]), key=f"tmin_{v}")
tmax = s4.number_input("Mission temperature max (°C)", value=float(s["mission_temperature_c"][1]), key=f"tmax_{v}")
funcs = st.multiselect("Required functions (D10)", list(FUNCTIONS), default=s["required_functions"], key=f"funcs_{v}")
settings = {"firmware_release": cfg["firmware"]["release_tag"], "battery_cells": int(cells),
            "required_functions": funcs, "avionics_mass_allocation_g": float(alloc),
            "mission_temperature_c": [float(tmin), float(tmax)]}
st.caption(f"Firmware release: {settings['firmware_release']} (fixed by config.json)")

try:
    config = B.config_from_rows(config_id, description, comps.to_dict("records"), links.to_dict("records"),
                                power.to_dict("records"), settings)
    errors = None
except (B.BuilderError, ValueError, TypeError) as e:
    config, errors = None, str(e)
if config is not None and B.unlisted_refs(config, choices):
    config, errors = None, ("not the locked catalog version (not saved, not assessed): "
                            + ", ".join(B.unlisted_refs(config, choices)))

diagram_save_run(config, errors, refs, cfg, prefix="bld")
