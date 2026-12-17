"""Deterministic prefill for the Extract page from the uploaded file name (no LLM, no SOURCES.md).

component_id: file name without .pdf, lower case, spaces and hyphens -> "_"; empty if it does not match the
component_id format. Component type: from the prefix before the first "_" (project naming convention);
empty if the prefix is unknown. Both stay editable on the page.
"""
from __future__ import annotations

import re
from typing import get_args

from core.catalog.models import COMPONENT_ID_RE, ComponentType

COMPONENT_TYPES: tuple[str, ...] = get_args(ComponentType)
PREFIX_TYPE: dict[str, str] = {
    "fc": "flight_controller",
    "gnss": "gnss",
    "tel": "telemetry_radio",
    "rx": "rc_receiver",
    "bec": "bec",
    "pm": "power_module",
}
assert set(PREFIX_TYPE.values()) <= set(COMPONENT_TYPES)


def component_id_from_filename(filename: str | None) -> str:
    if not filename:
        return ""
    stem = re.sub(r"\.pdf$", "", filename.strip(), flags=re.IGNORECASE)
    cid = re.sub(r"[ \-]", "_", stem.lower())
    return cid if re.fullmatch(COMPONENT_ID_RE, cid) else ""


def component_type_from_id(component_id: str) -> str | None:
    if not component_id or "_" not in component_id:
        return None
    return PREFIX_TYPE.get(component_id.split("_", 1)[0])


def prefill(filename: str | None) -> tuple[str, str | None]:
    cid = component_id_from_filename(filename)
    return cid, component_type_from_id(cid)
