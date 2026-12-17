"""Entry point: streamlit run app/streamlit_app.py  (run from avionics_tool/)."""
import sys
from pathlib import Path

TOOL_ROOT = Path(__file__).resolve().parents[1]
for _p in (TOOL_ROOT, TOOL_ROOT / "app"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import streamlit as st  

st.set_page_config(page_title="COTS Avionics Compatibility Tool", layout="wide")
nav = st.navigation({
    "Phase A: catalog (LLM + human review)": [
        st.Page("views/extract.py", title="Extract", default=True),
        st.Page("views/review.py", title="Review"),
        st.Page("views/catalog.py", title="Catalog"),
    ],
    "Phase B: assessment (deterministic, no LLM)": [
        st.Page("views/builder_guided.py", title="Configuration builder (guided)"),
        st.Page("views/assessment.py", title="Assessment"),
    ],
})
nav.run()
