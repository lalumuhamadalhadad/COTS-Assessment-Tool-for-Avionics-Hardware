from __future__ import annotations

from .models import InputTrace, RuleResult
from .status import PRIORITY, Status


def result(rule: str, instance: str, status: Status, message: str, inputs: list[InputTrace] | None = None,
           parameters: dict | None = None, fix_hint: str = "") -> RuleResult:
    return RuleResult(rule=rule, instance=instance, status=status, message=message, inputs=list(inputs or []),
                      parameters=dict(sorted((parameters or {}).items())), fix_hint=fix_hint)


def gate(rule: str, instance: str, gots: list, extra: list[InputTrace] | None = None) -> RuleResult | None:
    """Not applicable if a required field is not_applicable; Unknown if one is missing. None = continue."""
    traces = [g.trace for g in gots] + list(extra or [])
    na = [g for g in gots if g.na]
    if na:
        return result(rule, instance, Status.NA,
                      "not applicable: " + ", ".join(f"{g.trace.component}.{g.trace.field}" for g in na), traces)
    missing = [g for g in gots if g.missing]
    if missing:
        return result(rule, instance, Status.UNKNOWN,
                      "missing or unreviewed evidence: " + ", ".join(
                          f"{g.trace.component}.{g.trace.field} ({g.lookup.reason or g.lookup.review_status})"
                          for g in missing), traces)
    return None


def aggregate(results: list[RuleResult]) -> Status:
    """Paper 4.4.1: Conflict > Change Required > Unknown > Pass; Not applicable excluded; all NA -> NA."""
    applicable = [r.status for r in results if r.status is not Status.NA]
    if not applicable:
        return Status.NA
    return max(applicable, key=PRIORITY.__getitem__)


def rule_sort_key(r: RuleResult) -> tuple[int, str]:
    return int(r.rule[1:]), r.instance
