from __future__ import annotations

from .base import rule_sort_key
from .context import EngineContext
from .models import RuleResult
from .r_comm import r5, r6
from .r_electrical import r3, r4
from .r_firmware import r7, r8
from .r_mission import r11, r12
from .r_resources import r9, r10
from .r_wiring import r1, r2

RULES = (r1, r2, r3, r4, r5, r6, r7, r8, r9, r10, r11, r12)


def run(ctx: EngineContext) -> list[RuleResult]:
    results: list[RuleResult] = []
    for rule in RULES:
        results.extend(rule(ctx))
    return sorted(results, key=rule_sort_key)
