"""Assurance review items A1-A6 (RULES_SPEC section 3; definitions M3-1 C11).

Reported SEPARATELY from compatibility: evidence statuses (Documented / Not documented / Flagged / ...), never a
change to the configuration status. Screening evidence, not compliance findings.
"""
from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from core.config_model.models import BATTERY
from core.rules.context import EngineContext, Got
from core.rules.models import InputTrace, RuleResult
from core.rules.status import Status

REVIEWED = {"confirmed", "corrected", "filled"}
CRITICAL_TYPES = ("flight_controller", "gnss", "rc_receiver")


class AStatus(str, Enum):
    DOCUMENTED = "Documented"
    NOT_DOCUMENTED = "Not documented"
    FLAGGED = "Flagged"
    NOT_FLAGGED = "Not flagged"
    UNKNOWN = "Unknown"
    NA = "Not applicable"


class AssuranceResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item: str = Field(pattern=r"^A[1-6]$")
    subject: str
    status: AStatus
    message: str
    inputs: list[InputTrace] = Field(default_factory=list)
    details: dict = Field(default_factory=dict)


def _ar(item, subject, status, message, inputs=None, details=None) -> AssuranceResult:
    return AssuranceResult(item=item, subject=subject, status=status, message=message, inputs=list(inputs or []),
                           details=dict(sorted((details or {}).items())))


def _documented(g: Got) -> bool:
    return g.ok and bool(g.trace.pages) and bool(g.trace.evidence)


def a1(ctx: EngineContext, results: list[RuleResult]) -> list[AssuranceResult]:
    """Status is defined over catalog values only; harness assumptions (D13) are listed, never change it."""
    from core.rules.r_wiring import harness_assumptions
    res = _a1_catalog(ctx, results)
    assumed = harness_assumptions(ctx, results)
    if assumed:
        r = res[0]
        res = [_ar("A1", r.subject, r.status,
                   f"{r.message}; {len(assumed)} harness connection(s) rest on a planning assumption without a "
                   f"documented source", r.inputs, {**r.details, "harness_assumptions": assumed})]
    return res


def _a1_catalog(ctx: EngineContext, results: list[RuleResult]) -> list[AssuranceResult]:
    used = [(r.rule, r.instance, t) for r in results if r.status is not Status.NA for t in r.inputs
            if t.source == "catalog"]
    untraced = sorted({f"{t.component}.{t.field}" for _, _, t in used
                       if t.review_status not in REVIEWED or not t.pages or not t.evidence})
    n = len({(t.component, t.field) for _, _, t in used})
    if not used:
        return [_ar("A1", "configuration", AStatus.NA, "no catalog value used by an applicable rule")]
    if untraced:
        return [_ar("A1", "configuration", AStatus.NOT_DOCUMENTED,
                    f"{len(untraced)} of {n} catalog values used by R1-R12 lack a reviewed page + quote",
                    details={"untraced": untraced})]
    return [_ar("A1", "configuration", AStatus.DOCUMENTED,
                f"all {n} catalog values used by R1-R12 have a reviewed page + quote")]


def a2(ctx: EngineContext, identity: dict) -> list[AssuranceResult]:
    out = []
    for c in ctx.config.components:
        hw, fw = ctx.get(c.instance, "hardware_revision"), ctx.get(c.instance, "firmware_version")
        missing = [g.trace.field for g in (hw, fw) if not g.na and not _documented(g)]
        if hw.na and fw.na:
            out.append(_ar("A2", c.instance, AStatus.NA, "hardware_revision and firmware_version not applicable",
                           [hw.trace, fw.trace]))
        elif missing:
            out.append(_ar("A2", c.instance, AStatus.NOT_DOCUMENTED, "not identified: " + ", ".join(missing),
                           [hw.trace, fw.trace]))
        else:
            out.append(_ar("A2", c.instance, AStatus.DOCUMENTED, "hardware revision and firmware version identified",
                           [hw.trace, fw.trace]))
    gaps = sorted(k for k, v in identity.items() if v in (None, "", [], False))
    out.append(_ar("A2", "configuration",
                   AStatus.NOT_DOCUMENTED if gaps else AStatus.DOCUMENTED,
                   ("configuration identity incomplete: " + ", ".join(gaps)) if gaps else
                   "configuration identity: config hash, catalog record hashes, firmware tag + table hash, tool commit "
                   "(clean tree)", details=identity))
    return out


def a3(ctx: EngineContext) -> list[AssuranceResult]:
    out = []
    mission = ctx.config.settings.mission_temperature_c
    for c in ctx.config.components:
        temp, volt = ctx.get(c.instance, "operating_temperature"), ctx.get(c.instance, "supply_voltage")
        cur_a, cur_m = ctx.get(c.instance, "load_current_a"), ctx.get(c.instance, "max_continuous_current")
        traces = [temp.trace, volt.trace, cur_a.trace, cur_m.trace]
        if mission is not None:
            traces.append(ctx.cfg_trace("mission_temperature_c", list(mission)))
        if _documented(temp) and mission is not None:
            rng = ctx.as_range(temp, "operating_temperature")
            if rng is not None and not (rng[0] <= mission[0] and mission[1] <= rng[1]):
                out.append(_ar("A3", c.instance, AStatus.FLAGGED,
                               f"mission {mission[0]:g}..{mission[1]:g} °C outside operating {rng[0]:g}..{rng[1]:g} °C",
                               traces))
                continue
        missing = [n for n, ok in (("operating_temperature", _documented(temp)), ("supply_voltage", _documented(volt)),
                                   ("current (load_current_a or max_continuous_current)",
                                    _documented(cur_a) or _documented(cur_m))) if not ok]
        if missing:
            out.append(_ar("A3", c.instance, AStatus.NOT_DOCUMENTED, "not documented: " + ", ".join(missing), traces))
        else:
            note = "" if mission is not None else " (no mission temperature set: range not checked)"
            out.append(_ar("A3", c.instance, AStatus.DOCUMENTED,
                           "operating temperature, supply voltage and current documented" + note, traces))
    return out


def _reachable(edges: dict[str, set[str]], removed: str | None) -> set[str]:
    seen, stack = set(), [BATTERY]
    while stack:
        n = stack.pop()
        for m in edges.get(n, ()):
            if m != removed and m not in seen:
                seen.add(m)
                stack.append(m)
    return seen


def a4(ctx: EngineContext) -> list[AssuranceResult]:
    edges: dict[str, set[str]] = {}
    for pl in ctx.config.power_links:
        edges.setdefault(pl.source, set()).update(pl.loads)
    graph = [ctx.cfg_trace("power_links", [f"{pl.source}{'.' + pl.rail if pl.rail else ''}->{','.join(pl.loads)}"
                                           for pl in ctx.config.power_links])]
    out = []
    for c in ctx.config.components:
        t = ctx.component_type(c.instance)
        if t is None:
            out.append(_ar("A4", c.instance, AStatus.UNKNOWN, "component type unknown (record missing or not approved)",
                           graph))
            continue
        if t not in CRITICAL_TYPES:
            continue
        if c.instance not in _reachable(edges, None):
            out.append(_ar("A4", c.instance, AStatus.UNKNOWN, "no power path from BATTERY in the configuration", graph))
            continue
        spof = sorted(o.instance for o in ctx.config.components
                      if o.instance != c.instance and c.instance not in _reachable(edges, o.instance))
        if spof:
            names = [f"{s} (powered through FC rail)" if ctx.is_fc(s) else s for s in spof]
            out.append(_ar("A4", c.instance, AStatus.FLAGGED, f"single point of failure in the power path: "
                           f"{', '.join(names)}", graph, {"single_points": spof}))
        else:
            out.append(_ar("A4", c.instance, AStatus.NOT_FLAGGED, "no single component cuts the power path", graph))
    return out


def _external(ctx: EngineContext) -> list[tuple[str, str]]:
    """(instance, kind) with kind 'link' or 'receive_only' (GNSS).

    A5-A1 (2026-12-01): a component has an RF interface unless its reviewed `rf_frequency_range` is not_applicable
    (no radio). not_documented = a radio exists but its frequency is not documented: still assessed. So a telemetry
    radio, an RC receiver, an FC with an onboard wireless board (REVIEW_GUIDE §6 override) or any other component
    whose rf_frequency_range is not NA is an external link; a GNSS is listed as receive-only.
    Components without an approved record (type unknown) are reported Unknown by A5.
    """
    out = []
    for c in ctx.config.components:
        t = ctx.component_type(c.instance)
        if t is None or ctx.get(c.instance, "rf_frequency_range").na:
            continue
        out.append((c.instance, "receive_only" if t == "gnss" else "link"))
    return out


def a6(ctx: EngineContext) -> list[AssuranceResult]:
    out = []
    for inst, kind in _external(ctx):
        g = ctx.get(inst, "link_authentication")
        if kind == "receive_only":
            out.append(_ar("A6", inst, AStatus.NA, "GNSS: receive-only RF input (M3-1 C11)", [g.trace]))
        elif _documented(g):
            out.append(_ar("A6", inst, AStatus.DOCUMENTED, f"link authentication: {g.lookup.value}", [g.trace]))
        else:
            out.append(_ar("A6", inst, AStatus.NOT_DOCUMENTED, "no documented link authentication / access control",
                           [g.trace]))
    return out


def a5(ctx: EngineContext, a6_results: list[AssuranceResult]) -> list[AssuranceResult]:
    by = {r.subject: r for r in a6_results}
    unknown = [c.instance for c in ctx.config.components if ctx.component_type(c.instance) is None]
    out = []
    for inst, kind in _external(ctx):
        rf = ctx.get(inst, "rf_frequency_range")
        if kind == "receive_only":
            out.append(_ar("A5", inst, AStatus.NOT_FLAGGED, "receive-only RF input (GNSS), listed for completeness",
                           [rf.trace], {"kind": "receive_only"}))
            continue
        trusted = by[inst].status is AStatus.DOCUMENTED
        out.append(_ar("A5", inst, AStatus.NOT_FLAGGED if trusted else AStatus.FLAGGED,
                       "external link, authentication documented" if trusted else
                       "external link without documented authentication: untrusted",
                       [rf.trace], {"kind": "link", "trusted": trusted}))
    for inst in unknown:
        out.append(_ar("A5", inst, AStatus.UNKNOWN, "component type unknown: external-link status not determined"))
    return out


def run_assurance(ctx: EngineContext, results: list[RuleResult], identity: dict) -> list[AssuranceResult]:
    a6r = a6(ctx)
    out = a1(ctx, results) + a2(ctx, identity) + a3(ctx) + a4(ctx) + a5(ctx, a6r) + a6r
    return sorted(out, key=lambda r: (int(r.item[1:]), r.subject))
