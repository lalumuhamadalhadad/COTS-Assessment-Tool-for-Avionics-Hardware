"""Diagram, save and assessment block shared by the table builder and the guided builder (UI-2)."""
from __future__ import annotations

import time

import pandas as pd
import streamlit as st

from core.config_model import builder as B
from core.config_model.models import Configuration
from core.firmware.loader import FirmwareNotLocked
from core.io import load_model
from core.paths import FirmwareOverrideRefused
from core.report.report import build_report, config_sha256
from core.rules.context import EngineInputError


def diagram_save_run(config, errors, refs: dict, cfg: dict, prefix: str = "bld") -> None:
    ss = st.session_state
    k_saved, k_report = f"{prefix}_saved", f"{prefix}_report"
    if errors:
        st.warning(f"Not a valid configuration yet: {errors}")
    else:
        st.markdown("**Diagram** (solid: data links; dashed red: power)")
        st.graphviz_chart(B.to_dot(config, refs), width="stretch")
        if st.button("Save to data/configurations/", type="primary"):
            try:
                path, sha = B.save_configuration(config, cfg)
                ss[k_saved] = {"path": str(path), "name": path.name, "sha256": sha}
                ss.pop(k_report, None)
            except B.BuilderError as e:
                st.error(str(e))

    saved = ss.get(k_saved)
    if saved:
        st.success(f"Saved `data/configurations/{saved['name']}` · file SHA-256 `{saved['sha256']}`")
        if st.button("Run assessment"):
            c = load_model(Configuration, saved["path"])
            t0 = time.perf_counter()
            try:
                rep = build_report(c, cfg)
            except (EngineInputError, FirmwareNotLocked, FirmwareOverrideRefused, ValueError) as e:
                st.error(str(e))
                st.stop()
            ss[k_report] = {"name": saved["name"], "report": rep, "seconds": time.perf_counter() - t0,
                             "config_sha256": config_sha256(c)}
    rr = ss.get(k_report)
    if rr and saved and rr["name"] == saved["name"]:
        rep = rr["report"]
        counts = rep["status_counts"]
        st.info(f"**{rep['config_status']}** · " + " · ".join(f"{n} {k}" for k, n in counts.items())
                + f" · {rr['seconds']:.2f} s · configuration SHA-256 `{rr['config_sha256'][:16]}…`")
        for w in rep["warnings"]:
            st.warning(w)
        st.dataframe(pd.DataFrame([{k: r[k] for k in ("rule", "instance", "status", "message")}
                                   for r in rep["results"] if r["status"] != "Pass"]), hide_index=True, width="stretch")
        if st.button("Open in Assessment page"):
            ss["assess_config"] = f"configurations/{saved['name']}"
            st.switch_page("views/assessment.py")
