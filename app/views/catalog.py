"""Catalog page (Tier 2): records, review-status counts, note prefixes, review time, extraction cost.

Numbers come from core.catalog.summary; this page only displays them.
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

from core.catalog.summary import STATUSES, load_overview, summary
from ui.mode_banner import mode_banner

mode_banner()
st.title("Catalog")

ov = load_overview()
s = summary(ov)

m = st.columns(6)
m[0].metric("Approved", s["approved"])
m[1].metric("Drafts", s["drafts"])
m[2].metric("Not extracted", s["not_extracted"])
m[3].metric("Median review", f"{s['median_review_min']} min" if s["median_review_min"] is not None else "–",
            help="first review of each approved component; corrections (@v2, …) are counted separately")
m[4].metric("Corrected + filled", s["corrected_plus_filled"],
            help=f"in approved records, out of {s['fields_reviewed_in_approved']} reviewed fields")
m[5].metric("Extraction cost", f"${s['extraction_cost_usd']:.4f}")
n = st.columns(6)
n[5].metric("Acceptance rate", f"{s['acceptance_rate']:.1%}" if s["acceptance_rate"] is not None else "–",
            help=f"confirmed / extraction fields with a model value, approved records: "
                 f"{s['confirmed_of_model_approved']} / {s['model_values_approved']}")
n[0].metric("HALLUCINATION notes", s["hallucination_notes"])
n[1].metric("CONFLICT notes", s["conflict_notes"])
n[2].metric("VARIANT notes", s["variant_notes"])
n[3].metric("OVERRIDE notes", s["override_notes"])
n[4].metric("Manual fill", s["manual_fill"])
o = st.columns(6)
o[0].metric("NA by type default", s["na_type_default_approved"],
            help="approved records: not_applicable set automatically from REVIEW_GUIDE §6 when the draft was opened")
o[1].metric("NA by reviewer", s["na_reviewer_approved"],
            help="approved records: not_applicable chosen by the reviewer (all NA in records reviewed before "
                 "2026-11-23 count here)")
o[2].metric("Corrected versions", s["corrected_versions"], help="components whose latest version is @v2 or later")
o[3].metric("Correction review", f"{s['correction_review_min']} min",
            help="review time of later versions (@v2, …), kept separate from the first review")
o[4].metric("PORT-LIMIT notes", s["port_limit_notes"],
            help="bec_output_current of an FC without onboard BEC holds the documented port current limit (D14)")

if ov.invalid:
    st.error("Files in data/catalog that do not validate:\n" + "\n".join(f"- `{f}`: {e}" for f, e in ov.invalid))

if not ov.rows:
    st.info("No catalog records yet. Upload a datasheet on the Extract page.")
else:
    df = pd.DataFrame(ov.rows)
    cols = (["component_id", "status", "version", "component_type", "product"] + STATUSES
            + ["na_type_default", "na_reviewer", "acceptance_rate", "confirmed_of_model", "model_values",
               "hallucination", "conflict", "variant", "override", "port_limit", "active_review_s", "idle_excluded_s",
               "supersedes", "first_review_s", "correction_review_s", "reviewer", "approved_at",
               "attempts", "manual_fill", "extraction_latency_s", "extraction_cost_usd"])
    st.dataframe(df[cols], hide_index=True, width="stretch",
                 column_config={"active_review_s": st.column_config.NumberColumn("review, this version (s)", format="%.0f"),
                                "idle_excluded_s": st.column_config.NumberColumn(
                                    "idle excluded (s)", format="%.0f",
                                    help="time not counted: gaps between interactions longer than review.idle_limit_s"),
                                "extraction_cost_usd": st.column_config.NumberColumn("cost ($)", format="%.4f")})
    st.download_button("Download CSV", df.to_csv(index=False).encode("utf-8"), file_name="catalog_overview.csv",
                       mime="text/csv")
    c1, c2 = st.columns([3, 1])
    pick = c1.selectbox("Open in Review", [r["component_id"] if r["status"] == "Draft"
                                           else f"{r['component_id']}@v{r['version']}" for r in ov.rows])
    if c2.button("Open"):
        st.session_state["review_id"] = pick
        st.switch_page("views/review.py")

with st.expander(f"Datasheets not extracted yet ({len(ov.not_extracted)})"):
    st.write(", ".join(f"`{x}`" for x in ov.not_extracted) or "none")
if ov.revision_drafts:
    with st.expander(f"New versions in review ({len(ov.revision_drafts)})"):
        st.write(", ".join(f"`{x}`" for x in ov.revision_drafts))
if ov.superseded_drafts:
    with st.expander(f"Drafts superseded by an approved record ({len(ov.superseded_drafts)})"):
        st.write(", ".join(f"`{x}`" for x in ov.superseded_drafts))
