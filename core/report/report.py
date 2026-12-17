"""Diagnostic report (JSON). Decision M3-1 C12:
- no timestamp inside the report body: the same inputs give byte-identical reports (time only in the file name);
- identity of every input: configuration hash, catalog record hashes (+ combined hash), firmware table hash, lock,
  table version, rule parameters, config.json hash, tool commit + dirty flag;
- reports for evaluation must come from a clean working tree: dirty -> refused (for_evaluation=True) or a
  strong warning in the report otherwise.
"""
from __future__ import annotations

import datetime as dt
import subprocess
from pathlib import Path

from core.config_model.models import Configuration
from core.hashing import sha256_file, sha256_json
from core.io import dump_json_text
from core.paths import TOOL_ROOT, dir_for, firmware_paths, load_config
from core.rules.base import aggregate
from core.rules.context import EngineContext, build_context
from core.rules.engine import run
from core.rules.status import Status
from core.assurance.items import run_assurance
from core.catalog.lock import load_lock, lock_errors, lock_file_sha256

REPORT_FORMAT = 4
DIRTY_WARNING = "WORKING TREE DIRTY: this report is NOT valid for evaluation (uncommitted changes in the tool)."


class CatalogNotLocked(RuntimeError):
    pass


class CatalogLockMismatch(RuntimeError):
    pass


class DirtyWorkingTree(RuntimeError):
    pass


def tool_version(root: Path = TOOL_ROOT) -> dict:
    """Git commit of the tool and whether the working tree has uncommitted changes (tracked or untracked)."""
    def git(*args):
        return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True).stdout.strip()
    try:
        commit = git("rev-parse", "HEAD")
        dirty = bool(git("status", "--porcelain"))
    except (OSError, subprocess.CalledProcessError):
        return {"commit": None, "dirty": True, "error": "git not available"}
    return {"commit": commit, "dirty": dirty}


def config_sha256(config: Configuration) -> str:
    """Hash of the configuration; an absent harness (D13) is left out, so configurations written before D13
    keep their hash."""
    data = config.model_dump(mode="json", by_alias=True)
    for link in data["data_links"]:
        if link.get("harness") is None:
            link.pop("harness", None)
    return sha256_json(data)


def _lock_info(cfg: dict) -> dict | None:
    lock = load_lock(cfg)
    if lock is None:
        return None
    return {"catalog_sha256": lock["catalog_sha256"], "locked_at": lock["locked_at"],
            "lock_file_sha256": lock_file_sha256(cfg)}


def identity(ctx: EngineContext, cfg: dict, tool: dict, masks=None) -> dict:
    records = [{"instance": c.instance, "ref": c.component,
                "used_ref": ctx.record(c.instance).ref if ctx.record(c.instance) else None,
                "record_sha256": (ctx.record(c.instance).record_sha256 if ctx.record(c.instance) else None),
                "approved": bool(ctx.record(c.instance) and ctx.record(c.instance).review.approved)}
               for c in ctx.config.components]
    _, lock_path = firmware_paths(cfg)
    return {
        "configuration": {"config_id": ctx.config.config_id,
                          "sha256": config_sha256(ctx.config)},
        "catalog": {"records": records, "sha256": sha256_json(records),
                    "lock": _lock_info(cfg)},
        "firmware_table": {"file": ctx.fw_table_path.name, "sha256": ctx.fw_table_sha256,
                           "release_tag": ctx.fw.release_tag, "release_commit": ctx.fw.release_commit,
                           "table_version": ctx.fw.table_version, "lock_sha256": sha256_file(lock_path)},
        "rule_parameters": {"mu": ctx.params.mu, "cell_voltage_min_v": ctx.params.cell_v_min,
                            "cell_voltage_max_v": ctx.params.cell_v_max,
                            "r3_bounds": "inclusive" if ctx.params.r3_inclusive else "strict"},
        "config_json_sha256": sha256_json(cfg),
        "masks": sorted(({"instance": m.instance, "field": m.field} for m in masks or ()),
                        key=lambda m: (m["instance"], m["field"])),
        "tool": tool,
    }


def _identity_summary(ident: dict) -> dict:
    """Flat view used by A2 (configuration identity); empty or False items count as gaps."""
    return {"config_sha256": ident["configuration"]["sha256"],
            "catalog_records_hashed": all(r["record_sha256"] for r in ident["catalog"]["records"]),
            "firmware_tag": ident["firmware_table"]["release_tag"],
            "firmware_table_sha256": ident["firmware_table"]["sha256"],
            "tool_commit": ident["tool"].get("commit"),
            "tool_clean": not ident["tool"].get("dirty", True)}


def build_report(config: Configuration, cfg: dict | None = None, tool: dict | None = None,
                 for_evaluation: bool = False, masks=None) -> dict:
    """masks: scenario overlay (M6-2, mask_field), applied to in-memory copies of the records and listed in
    inputs.masks; a report with masks also carries a warning."""
    cfg = cfg or load_config()
    tool = tool if tool is not None else tool_version()
    if for_evaluation and tool.get("dirty", True):
        raise DirtyWorkingTree("evaluation reports need a clean working tree (commit first): " + DIRTY_WARNING)
    ctx = build_context(config, cfg, masks)
    lock = load_lock(cfg)
    used = [(c.instance, c.component, ctx.record(c.instance)) for c in config.components]
    lock_problems = lock_errors(lock, used, cfg) if lock is not None else []
    if for_evaluation:
        if lock is None:
            raise CatalogNotLocked("evaluation reports need a locked catalog (catalog_lock/LOCK.json)")
        if lock_problems:
            raise CatalogLockMismatch("catalog differs from its lock: " + "; ".join(lock_problems))
    results = run(ctx)
    ident = identity(ctx, cfg, tool, masks)
    assurance = run_assurance(ctx, results, _identity_summary(ident))
    counts = {s.value: sum(1 for r in results if r.status is s) for s in Status}
    warnings = [DIRTY_WARNING] if tool.get("dirty", True) else []
    warnings += [f"catalog lock: {p}" for p in lock_problems]
    warnings += [f"scenario mask: {m.instance}.{m.field} treated as not documented (overlay, catalog unchanged)"
                 for m in masks or ()]
    from core.rules.r_wiring import harness_assumptions
    warnings += [f"{lid}: R1 Pass rests on a harness declared as an assumption, without a documented source (D13)"
                 for lid in harness_assumptions(ctx, results)]
    warnings += [f"{r['instance']}: configuration names {r['ref']}; the latest approved version {r['used_ref']} "
                 f"was used (catalog correction, REVIEW_GUIDE §7)"
                 for r in ident["catalog"]["records"] if r["used_ref"] and r["used_ref"] != r["ref"]]
    return {
        "report_format": REPORT_FORMAT,
        "config_id": config.config_id,
        "config_status": aggregate(results).value,
        "status_counts": counts,
        "evaluation_ready": not tool.get("dirty", True),
        "warnings": warnings,
        "inputs": ident,
        "results": [r.model_dump(mode="json") for r in results],
        "assurance": [a.model_dump(mode="json") for a in assurance],
        "note": "Assurance items are screening evidence, not compliance findings; they do not change config_status.",
    }


def report_text(report: dict) -> str:
    return dump_json_text(report)


def save_report(report: dict, cfg: dict | None = None, now: dt.datetime | None = None) -> Path:
    """data/reports/<config_id>_<UTC time>.json; the time is only in the file name. Never overwrites."""
    now = now or dt.datetime.now(dt.timezone.utc)
    path = dir_for("reports", cfg or load_config()) / f"{report['config_id']}_{now:%Y-%m-%dT%H-%M-%SZ}.json"
    with path.open("x", encoding="utf-8", newline="\n") as fh:
        fh.write(report_text(report))
    return path
