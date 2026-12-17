from __future__ import annotations

from enum import Enum


class Status(str, Enum):
    PASS = "Pass"
    CHANGE = "Change Required"
    CONFLICT = "Conflict"
    UNKNOWN = "Unknown"
    NA = "Not applicable"


PRIORITY = {Status.CONFLICT: 3, Status.CHANGE: 2, Status.UNKNOWN: 1, Status.PASS: 0}

RULE_IDS = tuple(f"R{i}" for i in range(1, 13))
RULE_ID_RE = r"^R([1-9]|1[0-2])$"
