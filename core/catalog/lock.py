"""Catalog LOCK (principle 8: lock firmware -> lock catalog -> lock scenarios -> run), like firmware_ref/LOCK.json.

The lock lists, for every component, the latest approved version at lock time: ref, record SHA-256, SHA-256 of the
record file, source PDF and its SHA-256 (checked against the file), approval date. `catalog_sha256` is the SHA-256
of the canonical JSON of `components`. Location: <data root>/<config.json catalog_lock.file> (REAL mode:
avionics_tool/catalog_lock/LOCK.json, committed; a sandbox has its own lock for its own catalog).

After the lock, an evaluation report is refused when (lock_errors): a configuration names a version that is not the
one used (ref != used_ref), a component is not in the lock, a record differs from the lock (version or hash), a
locked record file is missing or changed, or a newer approved version exists for a locked component.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from core.hashing import sha256_file, sha256_json
from core.io import dump_json_text, load_model
from core.paths import data_root, dir_for, load_config

from .models import REF_RE, CatalogRecord

LOCK_FORMAT = 1


class CatalogLockError(RuntimeError):
    pass


def catalog_lock_path(cfg: dict | None = None) -> Path:
    cfg = cfg or load_config()
    return data_root() / cfg["catalog_lock"]["file"]


def approved_paths(component_id: str, cfg: dict | None = None) -> list[Path]:
    """Approved versions of one component, oldest first (numeric order). Local copy of drafts.approved_paths so that
    Phase B (report) does not import core.catalog.drafts -> core.extraction (no LLM code in Phase B)."""
    out = []
    for p in dir_for("catalog", cfg).glob(f"{component_id}@v*.json"):
        m = REF_RE.match(p.stem)
        if m and m.group(1) == component_id:
            out.append((int(m.group(2)), p))
    return [p for _, p in sorted(out)]


def _component_ids(cat: Path) -> list[str]:
    ids = set()
    for p in cat.glob("*@v*.json"):
        m = REF_RE.match(p.stem)
        if m:
            ids.add(m.group(1))
    return sorted(ids)


def build_lock(locked_by: str, prepared_by: str, tool_commit: str | None, now: dt.datetime,
               cfg: dict | None = None, check_pdfs: bool = True) -> dict:
    """Lock content for the latest approved version of every component (raises on an invalid record or PDF).
    check_pdfs=False only for synthetic test catalogs, which have no PDFs."""
    cfg = cfg or load_config()
    cat, ds = dir_for("catalog", cfg), dir_for("datasheets", cfg)
    components = {}
    for cid in _component_ids(cat):
        path = approved_paths(cid, cfg)[-1]
        rec = load_model(CatalogRecord, path)
        if not rec.review.approved or rec.record_sha256 != rec.compute_sha256():
            raise CatalogLockError(f"{path.name}: not an approved, sealed record")
        pdf = ds / rec.document.file
        if check_pdfs and not pdf.exists():
            raise CatalogLockError(f"{rec.ref}: source PDF {pdf.name} missing")
        if check_pdfs and sha256_file(pdf) != rec.document.sha256:
            raise CatalogLockError(f"{rec.ref}: {pdf.name} SHA-256 differs from the record")
        components[cid] = {"ref": rec.ref, "version": rec.version, "component_type": rec.component_type,
                           "record_sha256": rec.record_sha256, "file": path.name, "file_sha256": sha256_file(path),
                           "pdf": rec.document.file, "pdf_sha256": rec.document.sha256,
                           "approved_at": rec.review.approved_at.isoformat()}
    if not components:
        raise CatalogLockError("no approved records to lock")
    sources = ds / "SOURCES.md"
    return {"lock_format": LOCK_FORMAT, "locked_at": now.isoformat(), "locked_by": locked_by,
            "prepared_by": prepared_by, "tool_commit": tool_commit, "count": len(components),
            "catalog_sha256": sha256_json(components),
            "sources_md_sha256": sha256_file(sources) if sources.exists() else None,
            "components": components}


def write_lock(lock: dict, cfg: dict | None = None) -> Path:
    path = catalog_lock_path(cfg)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as fh:
        fh.write(dump_json_text(lock))
    return path


def load_lock(cfg: dict | None = None) -> dict | None:
    """The catalog lock, or None if the catalog is not locked. Raises if the lock file is inconsistent."""
    path = catalog_lock_path(cfg)
    if not path.exists():
        return None
    lock = json.loads(path.read_text(encoding="utf-8"))
    if lock.get("catalog_sha256") != sha256_json(lock.get("components", {})):
        raise CatalogLockError(f"{path}: catalog_sha256 does not match its components (lock file edited?)")
    return lock


def lock_file_sha256(cfg: dict | None = None) -> str | None:
    path = catalog_lock_path(cfg)
    return sha256_file(path) if path.exists() else None


def newer_versions(lock: dict, cfg: dict | None = None) -> list[str]:
    """Approved versions created after the lock for locked components (e.g. 'x@v3' when x@v2 is locked)."""
    out = []
    for cid, entry in lock["components"].items():
        for p in approved_paths(cid, cfg):
            v = int(REF_RE.match(p.stem).group(2))
            if v > entry["version"]:
                out.append(p.stem)
    return sorted(out)


def lock_errors(lock: dict, used: list[tuple[str, str, CatalogRecord | None]], cfg: dict | None = None) -> list[str]:
    """used: (instance, configured ref, record used by the engine). Empty list = consistent with the lock."""
    cfg = cfg or load_config()
    cat = dir_for("catalog", cfg)
    errors = []
    for inst, ref, rec in used:
        if rec is None:
            errors.append(f"{inst}: {ref} has no approved record")
            continue
        if rec.ref != ref:
            errors.append(f"{inst}: configuration names {ref} but {rec.ref} is used (ref != used_ref)")
        entry = lock["components"].get(rec.component_id)
        if entry is None:
            errors.append(f"{inst}: {rec.component_id} is not in the catalog lock")
        elif rec.ref != entry["ref"] or rec.record_sha256 != entry["record_sha256"]:
            errors.append(f"{inst}: {rec.ref} (record {str(rec.record_sha256)[:12]}…) differs from the lock "
                          f"({entry['ref']}, {entry['record_sha256'][:12]}…)")
    for cid, entry in sorted(lock["components"].items()):
        path = cat / entry["file"]
        if not path.exists():
            errors.append(f"{entry['ref']}: locked record file missing")
        elif sha256_file(path) != entry["file_sha256"]:
            errors.append(f"{entry['ref']}: record file changed since the lock")
    errors += [f"{ref}: new version approved after the catalog lock" for ref in newer_versions(lock, cfg)]
    return errors


def locked_version(component_id: str, cfg: dict | None = None) -> int | None:
    """Locked version of a component, or None (catalog not locked / component not locked). For page warnings."""
    try:
        lock = load_lock(cfg)
    except CatalogLockError:
        return None
    if lock is None or component_id not in lock["components"]:
        return None
    return lock["components"][component_id]["version"]
