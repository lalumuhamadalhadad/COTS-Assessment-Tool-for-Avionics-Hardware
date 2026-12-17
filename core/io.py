"""JSON load/save for all data files.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel

M = TypeVar("M", bound=BaseModel)


def load_json(path: str | Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def dump_json_text(obj) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"


def save_json(path: str | Path, obj) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(dump_json_text(obj))
    return p


def load_model(cls: type[M], path: str | Path) -> M:
    return cls.model_validate(load_json(path))


def save_model(model: BaseModel, path: str | Path) -> Path:
    return save_json(path, model.model_dump(mode="json"))
