"""Guided configuration builder (decision UI-2): role cards, one link per peripheral, "powered from" per load, live
diagram. Logic in core/config_model/guided.py; the configuration is built by the table builder's config_from_rows, so
the JSON schema and SHA-256 are the same as the table builder's. Saves only to data/configurations/ (never
overwrites); never lists or reads scenario files (blind evaluation). The table builder stays available.
"""
from __future__ import annotations

import streamlit as st

from core.config_model import builder as B
from core.config_model import guided as G
from core.config_model.models import Configuration
from core.firmware.loader import FirmwareNotLocked, load_locked_table
from core.io import load_model
from core.paths import FirmwareOverrideRefused, firmware_paths, load_config
from core.report.report import config_sha256
from core.rules.vocab import FUNCTIONS
from ui.builder_common import diagram_save_run
from ui.mode_banner import mode_banner

mode_banner()
st.title("Configuration builder — guided")
st.caption("Pick a component per role, the FC port and power source per device; the diagram updates live. "
           "Same JSON as the table builder (Configuration builder page), which stays available.")

cfg = load_config()
ss = st.session_state
choices, from_lock = B.catalog_choices(cfg)
refs = {r: i["type"] for r, i in choices.items()}
try:
    tpath, lpath = firmware_paths(cfg)
    fw = load_locked_table(tpath, lpath, cfg["firmware"]["release_tag"])
except (FirmwareNotLocked, FirmwareOverrideRefused, FileNotFoundError) as e:
    st.error(f"Firmware table not usable: {e}")
    st.stop()
services = sorted(fw.services)

DEFAULT_SETTINGS = {"firmware_release": cfg["firmware"]["release_tag"], "battery_cells": 4,
                    "required_functions": ["flight_control", "navigation", "telemetry", "rc_input", "power"],
                    "avionics_mass_allocation_g": 1000.0, "mission_temperature_c": [-10.0, 45.0]}
if "gbld" not in ss:
    ss.gbld, ss.gbld_ver = G.empty_state(DEFAULT_SETTINGS), 0

with st.sidebar:
    st.markdown("**Start from**")
    tmpl = B.templates(cfg)
    choice = st.selectbox("Template", ["(empty)"] + list(tmpl), key="g_template")
    if st.button("Load template", key="g_load"):
        try:
            if choice == "(empty)":
                ss.gbld = G.empty_state(DEFAULT_SETTINGS)
            else:
                st_ = G.state_from_config(load_model(Configuration, tmpl[choice]))
                st_["config_id"] = ""
                ss.gbld = st_
            ss.gbld_ver += 1
            ss.pop("gbld_saved", None)
            ss.pop("gbld_report", None)
            st.rerun()
        except G.GuidedError as e:
            st.error(str(e))

g, v = ss.gbld, ss.gbld_ver
c1, c2 = st.columns([1, 2])
config_id = c1.text_input("config_id (file name)", value=g["config_id"], key=f"g_cid_{v}",
                          help="letters, digits, _ and -; REF / S01–S30 / SX… are reserved")
description = c2.text_input("Description", value=g["description"], key=f"g_desc_{v}")

st.subheader("1 · Components by role")
if from_lock:
    st.caption("Only the locked catalog versions (catalog_lock/LOCK.json) are offered.")
else:
    st.warning("The catalog is not locked: every approved version is offered.")
unlisted = {i: r for i, r in g["roles"].items() if r and r not in choices}
if unlisted:
    st.warning("The loaded configuration uses versions that are not the locked catalog version: "
               + ", ".join(f"{i}: `{r}`" for i, r in unlisted.items())
               + ". Choose a locked version for each; it is not saved or assessed until then.")
roles: dict[str, str | None] = {}
for row in (G.ROLES[:2], G.ROLES[2:4], G.ROLES[4:]):
    for col, role in zip(st.columns(2), row):
        with col.container(border=True):
            st.markdown(f"**{role.title}** · `{role.instance}`")
            opts = G.choices(role, refs)
            cur = g["roles"].get(role.instance)
            sel = st.selectbox(f"{role.title} component", opts, index=opts.index(cur) if cur in opts else None,
                               format_func=lambda r: choices[r]["label"], placeholder="(none)",
                               key=f"g_role_{role.instance}_{v}", label_visibility="collapsed")
            roles[role.instance] = sel
            if sel:
                i = choices[sel]
                st.caption(f"{i['name']} · version {i['version']} · type {i['type']}  \n`{sel}`")
            elif role.instance in unlisted:
                st.caption(f"loaded: `{unlisted[role.instance]}` (not the locked version)")

st.subheader("2 · Data links (FC → device)")
ports = G.fc_ports(roles["FC"], fw)
port_label = dict(ports)
if roles["FC"] and not ports:
    st.warning("This FC is not in the locked firmware table: type the port names.")
links: dict[str, dict] = {}
idx = 0
for role in G.ROLES:
    inst = role.instance
    if inst not in G.PERIPHERALS or not roles.get(inst):
        continue
    idx += 1
    ref = roles[inst]
    base = g["links"].get(inst) if g["roles"].get(inst) == ref else None
    d = base or G.default_link(role, idx, ref, cfg)
    k = f"{inst}_{ref}_{v}"
    with st.container(border=True):
        st.markdown(f"**{d['id']}: FC → {inst}** ({ref})")
        a, b_, c_, d_ = st.columns(4)
        popts = [p for p, _ in ports]
        if d["fc_port"] and d["fc_port"] not in popts:
            popts = [d["fc_port"]] + popts
        fc_port = a.selectbox("FC port", popts, index=popts.index(d["fc_port"]) if d["fc_port"] else None,
                              format_func=lambda p: port_label.get(p, p), accept_new_options=True,
                              placeholder="choose", key=f"g_port_{k}")
        iface_opts = ["UART", "CAN", "I2C", "SPI", "PWM", "RCIN", "USB", "ANALOG"]
        interface = b_.selectbox("Interface", iface_opts, index=iface_opts.index(d["interface"]),
                                 key=f"g_iface_{k}")
        sopts = services if d["service"] in services else [d["service"]] + services
        service = c_.selectbox("Service (firmware table)", sopts, index=sopts.index(d["service"]), key=f"g_svc_{k}")
        baud = d_.number_input("Baud", min_value=1, step=1, value=d["baud"], key=f"g_baud_{k}",
                               placeholder="none")
        e, f, h_ = st.columns([1, 1, 1])
        fconn_opts = G.catalog_connectors(roles["FC"], cfg)
        if d["fc_connector"] and d["fc_connector"] not in fconn_opts:
            fconn_opts = [d["fc_connector"]] + fconn_opts
        fc_conn = e.selectbox("FC connector (catalog; editable)", fconn_opts,
                              index=fconn_opts.index(d["fc_connector"]) if d["fc_connector"] else None,
                              accept_new_options=True, placeholder="choose or type", key=f"g_fconn_{k}_{roles['FC']}")
        pconn_opts = G.catalog_connectors(ref, cfg)
        if d["periph_connector"] and d["periph_connector"] not in pconn_opts:
            pconn_opts = [d["periph_connector"]] + pconn_opts
        p_conn = f.selectbox(f"{inst} connector (catalog; editable)", pconn_opts,
                             index=pconn_opts.index(d["periph_connector"]) if d["periph_connector"] else None,
                             accept_new_options=True, placeholder="choose or type", key=f"g_pconn_{k}")
        p_port = h_.text_input(f"{inst} port", value=d["periph_port"] or "", key=f"g_pport_{k}")
        link = {"id": d["id"], "fc_port": fc_port, "fc_connector": fc_conn or "", "periph_port": p_port,
                "periph_connector": p_conn or "", "interface": interface, "service": service,
                "baud": int(baud) if baud else None, **G.B_EMPTY}
        if G.connectors_differ(link):
            st.markdown(f"Connectors differ (`{fc_conn}` ↔ `{p_conn}`): harness / adapter (leave blank if none)")
            x1, x2, x3 = st.columns([1, 1, 2])
            link["harness_end_a"] = x1.text_input("Harness end A", value=d["harness_end_a"] or "", key=f"g_ha_{k}")
            link["harness_end_b"] = x2.text_input("Harness end B", value=d["harness_end_b"] or "", key=f"g_hb_{k}")
            link["harness_description"] = x3.text_input("Harness description", value=d["harness_description"] or "",
                                                        key=f"g_hd_{k}")
            y1, y2, y3 = st.columns([1, 1, 2])
            link["harness_source_component"] = y1.text_input("Source component", key=f"g_hsc_{k}",
                                                             value=d["harness_source_component"] or "")
            link["harness_source_page"] = y2.number_input("Source page", min_value=1, step=1, key=f"g_hsp_{k}",
                                                          value=d["harness_source_page"], placeholder="none")
            link["harness_assumption"] = y3.checkbox("Assumption (no source)", value=bool(d["harness_assumption"]),
                                                     key=f"g_has_{k}")
        links[inst] = link

st.subheader("3 · Power")
r1, r2 = st.columns(2)
fc_rail = r1.text_input("FC 5 V rail name", value=g["fc_rail"], key=f"g_fcrail_{v}")
bec_rail = r2.text_input("BEC / power module output rail name", value=g["bec_rail"], key=f"g_becrail_{v}")
power: dict[str, str] = {}
present = [r for r in G.ROLES if roles.get(r.instance)]
for col, role in zip(st.columns(max(len(present), 1)), present):
    inst = role.instance
    opts = G.power_options(inst, roles, fc_rail, bec_rail)
    cur = g["power"].get(inst) if g["roles"].get(inst) == roles[inst] else None
    if cur is None:
        cur = G.default_power(inst).replace(G.DEFAULT_FC_RAIL, fc_rail)
    cur = cur if cur in opts else G.NOT_POWERED
    power[inst] = col.selectbox(f"{inst} powered from", opts, index=opts.index(cur),
                                key=f"g_pow_{inst}_{roles[inst]}_{v}")

with st.expander("Settings", expanded=False):
    s = g["settings"]
    s1, s2, s3, s4 = st.columns(4)
    cells = s1.number_input("Battery cells (S)", min_value=1, max_value=14, value=int(s["battery_cells"] or 4),
                            key=f"g_cells_{v}")
    alloc = s2.number_input("Avionics mass allocation (g)", min_value=1.0,
                            value=float(s["avionics_mass_allocation_g"] or 1000.0), key=f"g_alloc_{v}")
    temps = s["mission_temperature_c"] or [-10.0, 45.0]
    tmin = s3.number_input("Mission temperature min (°C)", value=float(temps[0]), key=f"g_tmin_{v}")
    tmax = s4.number_input("Mission temperature max (°C)", value=float(temps[1]), key=f"g_tmax_{v}")
    funcs = st.multiselect("Required functions (D10)", list(FUNCTIONS), default=s["required_functions"],
                           key=f"g_funcs_{v}")
settings = {"firmware_release": cfg["firmware"]["release_tag"], "battery_cells": int(cells),
            "required_functions": funcs, "avionics_mass_allocation_g": float(alloc),
            "mission_temperature_c": [float(tmin), float(tmax)]}

state = {"config_id": config_id, "description": description, "roles": roles, "links": links, "power": power,
         "fc_rail": fc_rail, "bec_rail": bec_rail, "settings": settings}
try:
    config, errors = G.to_config(state), None
except (B.BuilderError, ValueError, TypeError) as e:
    config, errors = None, str(e)
pending = [f"{i}: {r}" for i, r in unlisted.items() if roles.get(i) is None]
if pending:
    config, errors = None, "not the locked catalog version (not saved, not assessed): " + ", ".join(pending)

st.subheader("4 · Diagram, save, assess")
if errors:
    try:
        preview = G.to_config({**state, "config_id": config_id.strip() or "PREVIEW"})
        st.markdown("**Diagram (preview)** (solid: data links; dashed red: power)")
        st.graphviz_chart(B.to_dot(preview, refs), width="stretch")
    except (B.BuilderError, ValueError, TypeError):
        pass
if config is not None:
    st.caption(f"Configuration SHA-256 (same as the table builder for the same configuration): "
               f"`{config_sha256(config)}`")
diagram_save_run(config, errors, refs, cfg, prefix="gbld")
