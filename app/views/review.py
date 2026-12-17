"""Review page (Tier 1): verify every extracted value against the PDF page and quote, then approve.

All 25 fields reviewed one by one (no "confirm all"). Validation = CatalogRecord model.
Review time: active seconds with Pause/Resume, kept separate from extraction time.
Logic lives in core.catalog.review_ops; this page only displays and collects input.
"""
from __future__ import annotations

import datetime as dt
import time

import pandas as pd
import streamlit as st
from pydantic import ValidationError

from core.catalog import review_ops as ops
from core.catalog import lock as catalog_lock
from core.catalog.drafts import approved_paths, draft_path
from core.catalog.models import CatalogRecord
from core.io import load_model
from ui.mode_banner import mode_banner
from core.paths import dir_for, load_config

try:
    from streamlit_pdf_viewer import pdf_viewer
except ImportError:  # pragma: no cover
    pdf_viewer = None

cfg = load_config()
cat_dir = dir_for("catalog", cfg)
ds_dir = dir_for("datasheets", cfg)
threshold = cfg["review"]["evidence_match_threshold"]
idle_limit = float(cfg["review"]["idle_limit_s"])
autosave_s = float(cfg["review"]["autosave_s"])
ss = st.session_state

mode_banner()
st.title("Review")


def _records() -> dict[str, str]:
    out = {}
    for p in sorted(cat_dir.glob("*.draft.json")):
        out[p.name.removesuffix(".draft.json")] = p.name
    for p in sorted(cat_dir.glob("*@v*.json")):
        out[p.name.removesuffix(".json")] = p.name
    return out


files = _records()
if not files:
    st.info("No drafts yet. Upload a datasheet on the Extract page.")
    st.stop()
keys = list(files)
wanted = ss.get("review_id")
default = keys.index(wanted) if wanted in keys else 0
with st.sidebar:
    choice = st.selectbox("Component", keys, index=default)
    only_pending = st.checkbox("Show only pending fields", value=False)
    ss.setdefault("reviewer", "")
    reviewer = st.text_input("Reviewer", key="reviewer")
path = cat_dir / files[choice]
record = load_model(CatalogRecord, path)
read_only = record.review.approved

if not read_only and ss.get("review_loaded") != files[choice]:
    record, applied, to_check = ops.apply_type_defaults(record)
    if applied:
        ops.save_draft_progress(record, cfg)
    ss.review_defaults = {"file": files[choice], "applied": applied, "to_check": to_check}
info = ss.get("review_defaults")
if not read_only and info and info["file"] == files[choice]:
    if info["applied"]:
        st.info(f"Set to not_applicable by the default for {record.component_type} (REVIEW_GUIDE §6): "
                + ", ".join(f"`{n}`" for n in info["applied"])
                + ". Still visible and editable; changing one needs a note starting with `OVERRIDE:`.")
    if info["to_check"]:
        st.warning("Default not_applicable for this type, but the model gave a value; left pending. Check it: "
                   "not in the document → `not_applicable` + note `HALLUCINATION:`; function exists → "
                   "review the value + note `OVERRIDE:`. Fields: " + ", ".join(f"`{n}`" for n in info["to_check"]))

now = time.monotonic()
idle_now = 0.0
loaded = ss.get("review_loaded")
if loaded != files[choice] or ss.pop("review_reset_timer", False):
    prev = ss.get("review_clock")
    if loaded and prev is not None and prev.running and loaded.endswith(".draft.json"):
        prev.tick(now)
        ops.flush_review_time(cat_dir / loaded, prev, ss.get("review_started_at"), ss.get("reviewer") or None, now)
    ss.review_loaded = files[choice]
    ss.review_id = choice
    ss.review_clock = ops.ReviewClock.from_record(record, idle_limit, now, running=not read_only)
    ss.review_started_at = record.review.started_at or dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
else:
    idle_now = ss.review_clock.tick(now)
clock = ss.review_clock
if not read_only and clock.running and clock.due_flush(now, autosave_s):
    ops.flush_review_time(path, clock, ss.review_started_at, reviewer.strip() or None, now)


done, total = ops.progress(record)
ext = record.extraction
st.subheader(f"{record.product} · {record.component_type} · {record.manufacturer}")
st.caption(f"`{record.document.file}` · SHA-256 `{record.document.sha256[:12]}…` · "
           f"{ext.model_id} · prompt {ext.prompt_version} · {ext.attempts} attempt(s) · "
           f"{ext.latency_s:.1f} s · ${ext.cost_usd:.4f}"
           + (" · **manual fill**" if ext.manual_fill else ""))
try:
    cat_lock = catalog_lock.load_lock(cfg)
except catalog_lock.CatalogLockError as e:
    cat_lock = None
    st.error(f"Catalog lock file is inconsistent: {e}")
LOCK_NOTE = "Evaluation reports are refused until the catalog lock is renewed."
if cat_lock is not None:
    entry = cat_lock["components"].get(record.component_id)
    when = cat_lock["locked_at"][:10]
    if entry is None:
        st.warning(f"**Catalog locked ({when}).** `{record.component_id}` is not in the catalog lock. " + LOCK_NOTE)
    elif record.version > entry["version"]:
        state = "approved after the lock" if read_only else "a new version (draft)"
        st.warning(f"**Catalog locked ({when}).** `{record.component_id}` is locked at `{entry['ref']}`; this is "
                   f"version {record.version}, {state}. " + LOCK_NOTE)
if record.revision is not None:
    st.info(f"**Version {record.version}**: correction of `{record.revision.supersedes}` "
            f"(kept, read-only). Reason: {record.revision.reason}")
h1, h2, h3 = st.columns([3, 1, 1])
h1.progress(done / total, text=f"{done}/{total} fields reviewed")
mins, secs = divmod(int(clock.elapsed_s), 60)
h2.metric("Active review time", f"{mins:02d}:{secs:02d}",
          help=f"Counts time between interactions, at most {idle_limit / 60:.0f} min per gap. "
               f"Not counted so far: {clock.idle_excluded_s / 60:.1f} min. Saved to the draft every "
               f"{autosave_s:.0f} s, on Pause and when switching component.")
if read_only:
    h3.success(f"Approved {record.review.approved_at:%Y-%m-%d %H:%M} (read-only)")
elif not clock.running:
    h3.caption("Timer paused")
    if h3.button("Resume timer"):
        clock.resume(time.monotonic())
        st.rerun()
else:
    if h3.button("Pause timer"):
        t = time.monotonic()
        clock.pause(t)
        ops.flush_review_time(path, clock, ss.review_started_at, reviewer.strip() or None, t)
        st.rerun()
if idle_now > 0:
    st.info(f"{idle_now / 60:.1f} min without interaction were not counted as review time "
            f"(limit {idle_limit / 60:.0f} min per gap). Use Pause during breaks.")

pdf_path = ds_dir / record.document.file
grounded = ops.grounded_map(record, pdf_path, threshold)
left, right = st.columns([55, 45])

all_names = [*record.fields, *record.review_fields]
with right:
    focus = st.selectbox("Focus field (page + highlight in the viewer)", all_names, key="review_focus")
    ffr = record.fields.get(focus) or record.review_fields[focus]
    focus_page = ffr.final.pages[0] if ffr.final.pages else (ffr.model.page if ffr.model else None)

with left:
    if not pdf_path.exists():
        st.error(f"PDF not found: {pdf_path}")
    elif pdf_viewer is not None:
        ann = ops.evidence_annotations(pdf_path, focus_page, ffr.final.evidence)
        pdf_viewer(str(pdf_path), height=800, annotations=ann, scroll_to_page=focus_page,
                   key=f"pdf_{choice}_{focus}")
        if ffr.final.evidence and not ann:
            st.caption("Quote not found verbatim on the cited page (no highlight).")


def _frame(group: str) -> pd.DataFrame:
    df = pd.DataFrame(ops.rows_for(record, group))
    df.insert(df.columns.get_loc("status"), "grounded",
              df["field"].map(lambda n: {True: "✓", False: "✗", None: "–"}[grounded[n]]))
    if only_pending:
        df = df[df["status"] == "pending"]
    return df


common = {
    "field": st.column_config.TextColumn(disabled=True),
    "type": st.column_config.TextColumn(disabled=True, width="small"),
    "pages": st.column_config.TextColumn(help="physical PDF page(s), e.g. '3' or '3, 4'"),
    "grounded": st.column_config.TextColumn(disabled=True, width="small", help="quote found on the cited page"),
    "note": st.column_config.TextColumn(),
    "type_default": st.column_config.TextColumn("§6 default", disabled=True, width="small",
                                                help="NA = not_applicable by default for this component type "
                                                     "(REVIEW_GUIDE §6); another status needs an OVERRIDE: note"),
    "na_source": st.column_config.TextColumn("NA set by", disabled=True, width="small",
                                             help="type_default = §6 default applied when the draft was opened; "
                                                  "reviewer = chosen by the reviewer"),
}
with right:
    st.markdown("**Extraction fields (20)**")
    f_df = st.data_editor(
        _frame("fields"), hide_index=True, disabled=read_only, key=f"ed_fields_{choice}",
        column_config={**common,
                       "model_value": st.column_config.TextColumn("model value", disabled=True),
                       "model_page": st.column_config.NumberColumn("model page", disabled=True),
                       "status": st.column_config.SelectboxColumn(options=ops.EXTRACTION_STATUSES, required=True)})
    st.markdown("**Review fields (5, filled manually)**")
    r_df = st.data_editor(
        _frame("review_fields").drop(columns=["model_value", "model_page"]), hide_index=True,
        disabled=read_only, key=f"ed_review_{choice}",
        column_config={**common,
                       "status": st.column_config.SelectboxColumn(options=ops.REVIEW_FIELD_STATUSES, required=True)})


def _merge(group: str, edited: pd.DataFrame) -> list[dict]:
    """Edited rows (possibly filtered to pending) merged back into the full row list."""
    rows = {r["field"]: r for r in ops.rows_for(record, group)}
    for r in edited.to_dict("records"):
        rows[r["field"]].update({k: v for k, v in r.items() if k in rows[r["field"]]})
    return list(rows.values())


def _apply_all() -> CatalogRecord:
    rec = ops.apply_rows(record, "fields", _merge("fields", f_df))
    rec = ops.apply_rows(rec, "review_fields", _merge("review_fields", r_df))
    return ops.with_review_time(rec, clock.elapsed_s, reviewer.strip() or None, ss.review_started_at,
                                clock.idle_excluded_s)


def _show_errors(e: Exception):
    if isinstance(e, ValidationError):
        st.error("Not saved:\n" + "\n".join(f"- {x['msg']}" for x in e.errors()))
    else:
        st.error(f"Not saved: {e}")


if not read_only:
    with right:
        b1, b2, b3 = st.columns(3)
        if b1.button("Save", type="primary"):
            try:
                ops.save_draft_progress(_apply_all(), cfg)
                clock.last_flush = time.monotonic()
                st.toast("Draft saved")
                st.rerun()
            except (ValidationError, ops.ReviewError) as e:
                _show_errors(e)
        if b2.button(f"Reset '{focus}'"):
            try:
                ops.save_draft_progress(ops.reset_field(record, focus), cfg)
                st.rerun()
            except (ValidationError, ops.ReviewError) as e:
                _show_errors(e)
        pending = done < total
        no_reviewer = not reviewer.strip()
        if b3.button("Approve", disabled=pending or no_reviewer,
                     help="enabled when no field is pending (after Save) and the Reviewer name is filled in"):
            try:
                rec = _apply_all()
                ops.save_draft_progress(rec, cfg)
                approved = ops.approve(rec, dt.datetime.now(dt.timezone.utc).replace(microsecond=0))
                out = ops.save_approved(approved, cfg)
                ss.review_id = approved.ref
                ss.review_clock = None
                st.toast(f"Approved → {out.name} (record SHA-256 {approved.record_sha256[:12]}…)")
                st.rerun()
            except (ValidationError, ops.ReviewError) as e:
                _show_errors(e)

if read_only:
    newest = approved_paths(record.component_id, cfg)
    is_latest = bool(newest) and newest[-1].name == files[choice]
    dpath = draft_path(record.component_id, cfg)
    newer_draft = None
    if dpath.exists():
        try:
            d = load_model(CatalogRecord, dpath)
            newer_draft = d if d.version > record.version else None
        except (ValidationError, ValueError):
            newer_draft = None
    if record.version > 1:
        with st.expander("Correction summary"):
            st.code(ops.correction_summary(record), language="markdown")
    if not is_latest:
        st.caption(f"A newer approved version exists ({newest[-1].stem}); the catalog and the engine use it.")
    elif newer_draft is not None:
        st.caption(f"Draft of version {newer_draft.version} in progress: choose `{record.component_id}` in the sidebar.")
    else:
        with st.expander(f"Correct this record: create version {record.version + 1} (REVIEW_GUIDE §7)"):
            if cat_lock is not None:
                st.warning(f"The catalog is locked ({cat_lock['locked_at'][:10]}). A new version changes the locked "
                           "catalog. " + LOCK_NOTE)
            st.caption(f"`{record.ref}` stays saved, read-only and valid. The new draft starts from its values and "
                       "statuses; change only what is wrong. Its review time is recorded separately.")
            reason = st.text_area("Reason for the new version (required)", key=f"newver_reason_{choice}")
            if st.button(f"Create {record.component_id}@v{record.version + 1} draft", type="primary"):
                try:
                    ops.start_new_version(record.component_id, reason,
                                          dt.datetime.now(dt.timezone.utc).replace(microsecond=0), cfg)
                    ss.review_id = record.component_id
                    ss.review_reset_timer = True
                    st.rerun()
                except (ValidationError, ops.ReviewError) as e:
                    _show_errors(e)

with st.expander("Review status counts"):
    st.write({**ops.status_counts(record), **ops.na_counts(record)})
