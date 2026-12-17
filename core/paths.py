
from __future__ import annotations

import json
import os
from pathlib import Path

TOOL_ROOT = Path(__file__).resolve().parents[1]
DATA_KEYS = ("datasheets", "extractions", "catalog", "configurations", "reports")


def load_config(path: str | Path | None = None) -> dict:
    return json.loads(Path(path or TOOL_ROOT / "config.json").read_text(encoding="utf-8"))


def data_root() -> Path:
    env = os.environ.get("AVIONICS_DATA_ROOT")
    return Path(env).resolve() if env else TOOL_ROOT


def is_sandbox() -> bool:
    return data_root() != TOOL_ROOT


def dir_for(key: str, cfg: dict | None = None, create: bool = True) -> Path:
    cfg = cfg or load_config()
    base = data_root() if key in DATA_KEYS else TOOL_ROOT
    p = base / cfg["dirs"][key]
    if create:
        p.mkdir(parents=True, exist_ok=True)
    return p


def extraction_cfg(cfg: dict | None = None) -> dict:
    cfg = cfg or load_config()
    ex = dict(cfg["extraction"])
    if os.environ.get("AVIONICS_EXTRACTION_ADAPTER") == "mock":
        ex.update(adapter="mock", name="mock", model_id="mock",
                  ground_truth_dir=os.environ.get("AVIONICS_MOCK_GT_DIR", ""),
                  error_rate=float(os.environ.get("AVIONICS_MOCK_ERROR_RATE", "0")),
                  invalid_json_rate=float(os.environ.get("AVIONICS_MOCK_INVALID_RATE", "0")))
    return ex


def run_mode(cfg: dict | None = None) -> dict:
    ex = extraction_cfg(cfg)
    mock, sandbox = ex.get("adapter") == "mock", is_sandbox()
    if mock and sandbox:
        mode = "MOCK SANDBOX"
    elif not mock and not sandbox:
        mode = "REAL"
    elif not mock and sandbox:
        mode = "REAL API, SANDBOX DATA"
    else:
        mode = "MOCK WITHOUT SANDBOX (extraction refused)"
    return {"mode": mode, "adapter": ex.get("adapter"), "model_id": ex.get("model_id"),
            "data_root": str(data_root()), "sandbox": sandbox}


class FirmwareOverrideRefused(RuntimeError):
    pass


def firmware_paths(cfg: dict | None = None) -> tuple[Path, Path]:
    cfg = cfg or load_config()
    env_t, env_l = os.environ.get("AVIONICS_FIRMWARE_TABLE"), os.environ.get("AVIONICS_FIRMWARE_LOCK")
    if env_t or env_l:
        if not is_sandbox():
            raise FirmwareOverrideRefused("AVIONICS_FIRMWARE_TABLE/LOCK are only allowed with a sandbox data root")
        if not (env_t and env_l):
            raise FirmwareOverrideRefused("set both AVIONICS_FIRMWARE_TABLE and AVIONICS_FIRMWARE_LOCK")
        return Path(env_t), Path(env_l)
    return TOOL_ROOT / cfg["firmware"]["table"], TOOL_ROOT / cfg["firmware"]["lock"]
