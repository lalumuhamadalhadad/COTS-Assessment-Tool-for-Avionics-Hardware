"""Extract page (Tier 1, D12-R1): thin wrapper over core.extraction.batch.

upload PDF + metadata -> extract_document (same function as the CLI) -> draft -> Review page.
No extraction logic here. The API key is never shown.
"""
from __future__ import annotations

import datetime as dt
import os

import streamlit as st
from pydantic import ValidationError

from core.catalog.drafts import DraftExists, draft_from_run, existing_record, save_draft
from core.extraction.batch import DocumentMeta, MockNotAllowed, PromptVersionMismatch, extract_document
from ui.mode_banner import mode_banner
from ui.prefill import COMPONENT_TYPES, prefill
from core.extraction.intake import PdfConflict, SyntheticInRealMode, stage2_test_matches, store_pdf
from core.paths import extraction_cfg, load_config

cfg = load_config()
ex = extraction_cfg(cfg)

mode_banner()
st.title("Extract")
st.caption("Phase A · upload a datasheet → Gemini extraction (prompt v1.2) → human review")


def _api_key_available() -> bool:
    env_name = ex.get("api_key_env", "GEMINI_API_KEY")
    if os.environ.get(env_name):
        return True
    try:
        if env_name in st.secrets:
            os.environ[env_name] = str(st.secrets[env_name])
            return True
    except Exception:  # noqa: BLE001
        pass
    return False


with st.expander("Extraction settings (config.json)", expanded=False):
    st.write({k: ex.get(k) for k in ("adapter", "model_id", "prompt_version", "temperature", "seed",
                                     "schema_mode", "max_reextractions")})
    if ex["adapter"] == "gemini":
        st.write("API key available:", _api_key_available())

running = st.session_state.get("extract_running", False)

upload = st.file_uploader("Datasheet PDF", type=["pdf"])
pre_id, pre_type = prefill(upload.name if upload is not None else None)
slot = upload.file_id if upload is not None else "none"
c1, c2 = st.columns(2)
component_id = c1.text_input("component_id", value=pre_id, key=f"cid_{slot}", placeholder="e.g. gnss_holybro_m10",
                             help="lower case, digits and _; becomes the file name. Prefilled from the file name "
                                  "when it matches this format; editable.")
if pre_id:
    c1.caption("prefilled from filename")
component_type = c2.selectbox("Component type", COMPONENT_TYPES,
                              index=COMPONENT_TYPES.index(pre_type) if pre_type else None,
                              placeholder="choose a type", key=f"ctype_{slot}",
                              help="Prefilled from the component_id prefix (fc_, gnss_, tel_, rx_, bec_, pm_); editable.")
if pre_type:
    c2.caption("prefilled from filename")
manufacturer = c1.text_input("Manufacturer", key=f"mfr_{slot}")
product = c2.text_input("Product", key=f"prod_{slot}")
source_url = c1.text_input("Source URL", key=f"url_{slot}")
downloaded_on = c2.date_input("Downloaded on", value=dt.date.today(), key=f"date_{slot}")
source_type = c1.selectbox("Source type", ["native_pdf", "web_print", "scanned_pdf"])
ready = upload is not None and component_type is not None
if not ready:
    st.caption("Upload a PDF and choose the component type to enable extraction.")
submitted = st.button("Upload and extract", type="primary", disabled=running or not ready)

if submitted and not running:
    if component_type is None:
        st.error("Choose the component type first.")
        st.stop()
    try:
        meta = DocumentMeta(component_id=component_id.strip(), component_type=component_type,
                            manufacturer=manufacturer.strip(), product=product.strip(),
                            source_url=source_url.strip() or None, downloaded_on=downloaded_on,
                            source_type=source_type)
    except ValidationError as e:
        st.error("Check the form: " + "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()))
        st.stop()
    if upload is None:
        st.error("Upload a PDF first.")
        st.stop()
    found = existing_record(meta.component_id, cfg)
    if found:
        st.error(f"`{found.name}` already exists for this component; open it in Review instead.")
        st.session_state["review_id"] = meta.component_id
        st.page_link("views/review.py", label="Open in Review", icon=":material/rate_review:")
        st.stop()
    if ex["adapter"] == "gemini" and not _api_key_available():
        st.error(f"Set {ex.get('api_key_env', 'GEMINI_API_KEY')} in the environment or .streamlit/secrets.toml.")
        st.stop()
    try:
        pdf_path, sha = store_pdf(meta.component_id, upload.getvalue(), cfg)
    except (PdfConflict, SyntheticInRealMode, ValueError) as e:
        st.error(str(e))
        st.stop()
    match = stage2_test_matches(sha)
    if match:
        st.warning(f"This PDF is identical to the Stage 2 test-set file `{match}` (principle 9). "
                   "Continue only if this use is intended.")

    st.session_state["extract_running"] = True
    try:
        with st.status("Extracting…", expanded=True) as status:
            st.write(f"`{pdf_path.name}` · SHA-256 `{sha[:12]}…` · {ex['model_id']} · prompt {ex['prompt_version']}")
            run = extract_document(pdf_path, meta, cfg)
            for a in run.attempts:
                st.write(f"Attempt {a['attempt']}: schema valid = {a['schema_valid']}"
                         + (f" · {a['error'][:120]}" if a.get("error") else ""))
            draft = draft_from_run(run, meta)
            path = save_draft(draft, cfg)
            label = "Manual fill needed (no valid output after re-extraction)" if run.manual_fill else "Extraction done"
            status.update(label=label, state="error" if run.manual_fill else "complete")
    except (PromptVersionMismatch, MockNotAllowed, DraftExists, SyntheticInRealMode) as e:
        st.error(str(e))
        st.stop()
    finally:
        st.session_state["extract_running"] = False

    st.success(f"Draft `{path.name}` · attempts {len(run.attempts)} · latency {run.latency_s:.1f} s · "
               f"tokens {run.tokens_in}/{run.tokens_out}/{run.tokens_thought} · cost ${run.cost_usd:.4f}")
    st.session_state["review_id"] = meta.component_id
    st.session_state["review_reset_timer"] = True
    st.switch_page("views/review.py")
