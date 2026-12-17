"""Datasheet intake for the Extract page: store the uploaded PDF and run the guards.

- store_pdf: writes data/datasheets/<component_id>.pdf; refuses to replace an existing file
  with a different SHA-256 (no silent replace).
- guard_real_mode: with project data, refuses the synthetic sandbox sample and ids containing "mock".
- stage2_test_matches: SHA-256 comparison with the Stage 2 test-set PDFs (principle 9).
  The Stage 2 folder is only read.
"""
from __future__ import annotations

import hashlib
from functools import lru_cache
from pathlib import Path

from core.paths import TOOL_ROOT, dir_for, is_sandbox

STAGE2_TEST_DIR = TOOL_ROOT.parent / "llm_eval_py" / "datasheets" / "test"


KNOWN_SYNTHETIC_SHA256 = {
    "0daea1032a4efbb57a01b5b94a5dbb0fc1fa6fc410a11dd0637541e48506c415",
}
SANDBOX_SAMPLE = TOOL_ROOT / ".sandbox" / "sample_datasheet.pdf"


class PdfConflict(RuntimeError):
    pass


class SyntheticInRealMode(RuntimeError):
    pass


def synthetic_hashes() -> set[str]:
    out = set(KNOWN_SYNTHETIC_SHA256)
    if SANDBOX_SAMPLE.exists():
        out.add(sha256_bytes(SANDBOX_SAMPLE.read_bytes()))
    return out


def guard_real_mode(component_id: str, sha: str) -> None:
    """With the project data root (not a sandbox): refuse the sandbox sample PDF and any
    component_id containing 'mock'. No effect inside a sandbox."""
    if is_sandbox():
        return
    if "mock" in component_id.lower():
        raise SyntheticInRealMode(f"component_id {component_id!r} contains 'mock': not allowed with project data "
                                  "(use a sandbox data root, AVIONICS_DATA_ROOT)")
    if sha in synthetic_hashes():
        raise SyntheticInRealMode("this PDF is the synthetic sandbox sample: not allowed with project data "
                                  "(use a sandbox data root, AVIONICS_DATA_ROOT)")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def store_pdf(component_id: str, data: bytes, cfg: dict | None = None) -> tuple[Path, str]:
    if not data.startswith(b"%PDF-"):
        raise ValueError("uploaded file is not a PDF")
    sha = sha256_bytes(data)
    guard_real_mode(component_id, sha)
    path = dir_for("datasheets", cfg) / f"{component_id}.pdf"
    if path.exists():
        old = sha256_bytes(path.read_bytes())
        if old != sha:
            raise PdfConflict(f"{path.name} already exists with a different SHA-256 ({old[:12]}…); not replaced")
        return path, sha
    with path.open("xb") as fh:
        fh.write(data)
    return path, sha


@lru_cache(maxsize=1)
def _stage2_hashes(folder: str) -> dict[str, str]:
    d = Path(folder)
    return {sha256_bytes(p.read_bytes()): p.name for p in sorted(d.glob("*.pdf"))} if d.is_dir() else {}


def stage2_test_matches(sha: str, folder: Path = STAGE2_TEST_DIR) -> str | None:
    """File name in the Stage 2 test folder with the same SHA-256, or None."""
    return _stage2_hashes(str(folder)).get(sha)
