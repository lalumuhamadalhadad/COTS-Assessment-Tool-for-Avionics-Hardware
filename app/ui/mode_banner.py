"""Show the extraction mode and data folder when using a non-default environment.

Guards against a "mock" dry run reaching the real API and real data when the sandbox environment is not set
in the Streamlit terminal.
"""
from __future__ import annotations

import streamlit as st

from core.paths import run_mode


def mode_banner() -> dict:
    m = run_mode()
    if m["mode"] == "REAL":
        return m

    text = (f"### {m['mode']}\n"
            f"Extraction adapter: **{m['adapter']}** ({m['model_id']}) · data folder: `{m['data_root']}`")
    if m["mode"] == "MOCK SANDBOX":
        st.warning(text + "\n\nNo API calls; results stay in the sandbox and are never catalog records.",
                   icon=":material/science:")
    else:
        st.warning(text, icon=":material/warning:")
    return m
