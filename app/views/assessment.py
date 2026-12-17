"""Assessment page (Tier 1, note 95 §4): choose a configuration JSON, run the deterministic engine (no LLM),
show the configuration status, every rule result with its source trace, assurance (separate) and Unknowns.
All logic is in core/ (rules, assurance, report); this page only displays and exports.
"""
from __future__ import annotations

import time

import pandas as pd
import streamlit as st
from pydantic import ValidationError

from core.catalog.models import CatalogRecord
from core.config_model.models import Configuration
from core.firmware.loader import FirmwareNotLocked, load_locked_table
from core.hashing import sha256_file
from core.io import load_model
from core.paths import FirmwareOverrideRefused, TOOL_ROOT, dir_for, firmware_paths, load_config
from core.report import views
from core.catalog.lock import CatalogLockError
from core.report.report import (CatalogLockMismatch, CatalogNotLocked, DirtyWorkingTree, build_report, report_text,
                                 save_report)
from core.rules.context import EngineInputError
from ui.mode_banner import mode_banner

mode_banner()
st.title("Assessment")
st.caption("Phase B · deterministic rule engine R1–R12 + assurance A1–A6 · no LLM")

cfg = load_config()
ss = st.session_state
STATUS_UI = {"Conflict": st.error, "Change Required": st.warning, "Unknown": st.info, "Pass": st.success,
             "Not applicable": st.info}


def _config_files() -> dict[str, str]:
    out = {f"configurations/{p.name}": str(p) for p in sorted(dir_for("configurations", cfg).glob("*.json"))}
    ref = TOOL_ROOT / "scenarios" / "REF.json"
    if ref.exists():
        out["scenarios/REF.json"] = str(ref)
    return out


files = _config_files()
with st.sidebar:
    st.markdown("**Configuration**")
    if not files:
        st.info("No configuration files in data/configurations.")
        st.stop()
    names = list(files)
    pick = st.selectbox("File", names, index=names.index(ss["assess_config"]) if ss.get("assess_config") in names else 0)
    ss["assess_config"] = pick
    try:
        config = load_model(Configuration, files[pick])
    except (ValidationError, ValueError) as e:
        st.error(f"Configuration does not validate:\n\n{e}")
        st.stop()
    try:
        tpath, lpath = firmware_paths(cfg)
        fw = load_locked_table(tpath, lpath, cfg["firmware"]["release_tag"])
        st.markdown(f"**Firmware** {fw.release_tag} · table v{fw.table_version} · 🔒 `{sha256_file(tpath)[:10]}…`")
    except (FirmwareNotLocked, FirmwareOverrideRefused, FileNotFoundError) as e:
        st.error(f"Firmware table not usable: {e}")
        st.stop()
    cat_dir = dir_for("catalog", cfg)
    approved = 0
    for c in config.components:
        p = cat_dir / f"{c.component}.json"
        try:
            approved += p.exists() and load_model(CatalogRecord, p).review.approved
        except (ValidationError, ValueError):
            pass
    st.markdown(f"**Catalog** {approved}/{len(config.components)} components approved")
    for_eval = st.checkbox("Evaluation report (requires a clean working tree)", value=False)
    run = st.button("Run assessment", type="primary")

if run:
    t0 = time.perf_counter()
    try:
        report = build_report(config, cfg, for_evaluation=for_eval)
    except (DirtyWorkingTree, EngineInputError, FirmwareNotLocked, FirmwareOverrideRefused, CatalogNotLocked,
            CatalogLockMismatch, CatalogLockError) as e:
        st.error(str(e))
        st.stop()
    ss["assess_result"] = {"config": pick, "report": report, "seconds": time.perf_counter() - t0}

res = ss.get("assess_result")
if not res or res["config"] != pick:
    st.info("Choose a configuration and press **Run assessment**.")
    st.stop()
report, seconds = res["report"], res["seconds"]

counts = report["status_counts"]
STATUS_UI[report["config_status"]](
    f"## {report['config_status'].upper()}\n"
    + " · ".join(f"{counts[k]} {k}" for k in views.ORDER) + f" · assessed in {seconds:.2f} s")
for w in report["warnings"]:
    st.error(f"**{w}**")

with st.expander("Configuration summary"):
    recs = {r["instance"]: r for r in report["inputs"]["catalog"]["records"]}
    st.dataframe(pd.DataFrame([{"instance": c.instance, "component": c.component,
                                "approved": recs[c.instance]["approved"]} for c in config.components]),
                 hide_index=True, width="stretch")
    st.dataframe(pd.DataFrame([{"id": l.id, "from": f"{l.from_.instance}.{l.from_.port}",
                                "to": f"{l.to.instance}.{l.to.port}", "interface": l.interface, "service": l.service,
                                "baud": l.baud} for l in config.data_links]), hide_index=True, width="stretch")
    st.dataframe(pd.DataFrame([{"source": p.source, "rail": p.rail, "loads": ", ".join(p.loads)}
                               for p in config.power_links]), hide_index=True, width="stretch")
    st.json(config.settings.model_dump(mode="json"), expanded=False)

tab_c, tab_t, tab_a, tab_u = st.tabs(["Compatibility", "Traceability", "Assurance", "Unknowns"])

with tab_c:
    rows = views.result_rows(report)
    f1, f2 = st.columns(2)
    st_filter = f1.multiselect("Status", views.ORDER, default=[s for s in views.ORDER if s != "Not applicable"])
    cat_filter = f2.multiselect("Category", sorted(set(views.CATEGORY.values())))
    shown = [r for r in rows if r["status"] in st_filter and (not cat_filter or r["category"] in cat_filter)]
    st.dataframe(pd.DataFrame(shown, columns=["rule", "category", "instance", "status", "message", "fix_hint"]),
                 hide_index=True, width="stretch")
    by_key = {(r["rule"], r["instance"]): r for r in report["results"]}
    for r in shown:
        if r["status"] == "Pass":
            continue
        full = by_key[(r["rule"], r["instance"])]
        with st.expander(f"{r['rule']} · {r['instance']} · {r['status']}"):
            st.write(r["message"])
            if r["fix_hint"]:
                st.caption(f"Fix: {r['fix_hint']}")
            if full["parameters"]:
                st.write(full["parameters"])
            st.dataframe(pd.DataFrame(full["inputs"]), hide_index=True, width="stretch")

with tab_t:
    st.caption("Every input used by the rules: catalog values with page, quote and review status; "
               "firmware-table and configuration inputs are marked by source.")
    st.dataframe(pd.DataFrame(views.trace_rows(report)), hide_index=True, width="stretch")

with tab_a:
    st.warning("Assurance items are **screening evidence, not compliance findings**. "
               "They do not change the configuration status.")
    st.dataframe(pd.DataFrame(views.assurance_rows(report)), hide_index=True, width="stretch")

with tab_u:
    unk = views.unknown_rows(report)
    if unk:
        st.dataframe(pd.DataFrame(unk), hide_index=True, width="stretch")
    else:
        st.success("No Unknown results.")

d1, d2, d3, d4 = st.columns(4)
d1.download_button("Download JSON", report_text(report).encode("utf-8"), f"{report['config_id']}_report.json",
                   "application/json")
d2.download_button("Download CSV", views.results_csv(report).encode("utf-8"), f"{report['config_id']}_results.csv",
                   "text/csv")
d3.download_button("Download Markdown", views.report_markdown(report).encode("utf-8"),
                   f"{report['config_id']}_report.md", "text/markdown")
if d4.button("Save report to data/reports"):
    try:
        st.success(f"Saved `{save_report(report, cfg).name}`")
    except FileExistsError:
        st.warning("A report with this name exists; try again in a second.")
