"""Load the firmware reference table.

load_table()        -> any table, for viewing/editing the draft.
load_locked_table() -> only a locked table whose file hash matches LOCK.json;
                       the rule engine and evaluation must use this one.

LOCK.json format: {"file": "...json", "sha256": "...", "release_tag": "...",
                   "locked_at": "...", "locked_by": "..."}
"""
from __future__ import annotations

from pathlib import Path

from core.hashing import sha256_file
from core.io import load_json, load_model

from .models import FirmwareTable


class FirmwareNotLocked(RuntimeError):
    pass


def load_table(path: str | Path) -> FirmwareTable:
    return load_model(FirmwareTable, path)


def load_locked_table(path: str | Path, lock_path: str | Path, release_tag: str) -> FirmwareTable:
    path, lock_path = Path(path), Path(lock_path)
    if not lock_path.exists():
        raise FirmwareNotLocked(f"{lock_path} does not exist; lock the firmware table first")
    lock = load_json(lock_path)
    table = load_table(path)
    if table.status != "locked":
        raise FirmwareNotLocked(f"{path.name} has status '{table.status}'")
    if lock.get("file") != path.name:
        raise FirmwareNotLocked(f"LOCK.json is for {lock.get('file')}, not {path.name}")
    if sha256_file(path) != lock.get("sha256"):
        raise FirmwareNotLocked(f"{path.name} changed after locking (hash mismatch)")
    if table.release_tag != release_tag or lock.get("release_tag") != release_tag:
        raise FirmwareNotLocked(f"table release {table.release_tag} != configured release {release_tag}")
    return table
