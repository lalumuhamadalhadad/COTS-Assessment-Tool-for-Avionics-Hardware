from __future__ import annotations

from .base import result
from .context import EPS, EngineContext
from .models import RuleResult
from .status import Status
from .vocab import DEFAULT_FUNCTIONS, FUNCTIONS


def r11(ctx: EngineContext) -> list[RuleResult]:
    required = list(ctx.config.settings.required_functions)
    req_trace = ctx.cfg_trace("required_functions", required)
    if not required:
        return [result("R11", "configuration", Status.NA, "no required functions in the configuration", [req_trace])]
    bad = sorted(set(required) - set(FUNCTIONS))
    if bad:
        return [result("R11", "configuration", Status.UNKNOWN,
                       f"unknown function token(s) {', '.join(bad)}; vocabulary (D10): {', '.join(FUNCTIONS)}",
                       [req_trace])]
    covered: dict[str, list[str]] = {}
    traces, unreviewed = [req_trace], []
    for c in ctx.config.components:
        t = ctx.component_type(c.instance)
        if t is None:                                           
            unreviewed.append(c.instance)
            continue
        traces.append(ctx.cfg_trace("component_type", t, c.instance))
        funcs = set(DEFAULT_FUNCTIONS.get(t, ()))
        if t == "flight_controller":                            
            ev = ctx.get(c.instance, "bec_output_voltage")       
            if ev.ok:
                funcs.add("power")
                traces.append(ev.trace)
        for f in funcs:
            covered.setdefault(f, []).append(c.instance)
    missing = [f for f in required if f not in covered]
    params = {"required": ", ".join(required)}
    cover = "; ".join(f"{f}: {', '.join(sorted(covered[f]))}" for f in required if f in covered)
    if not missing:
        return [result("R11", "configuration", Status.PASS, f"all required functions covered ({cover})", traces, params)]
    if unreviewed:
        return [result("R11", "configuration", Status.UNKNOWN,
                       f"not covered by approved components: {', '.join(missing)}; components without an approved "
                       f"record: {', '.join(unreviewed)}", traces, params)]
    return [result("R11", "configuration", Status.CONFLICT, f"required function(s) not covered: {', '.join(missing)}",
                   traces, params, f"add a component providing {', '.join(missing)}")]


def r12(ctx: EngineContext) -> list[RuleResult]:
    alloc = ctx.config.settings.avionics_mass_allocation_g
    traces = [ctx.cfg_trace("avionics_mass_allocation_g", alloc)]
    if alloc is None:
        return [result("R12", "configuration", Status.UNKNOWN,
                       "avionics mass allocation not set in the configuration (input from sizing, D10)", traces)]
    known, missing = 0.0, []
    for c in ctx.config.components:
        g = ctx.get(c.instance, "mass")
        traces.append(g.trace)
        if g.na:
            continue                                            
        if g.missing:
            missing.append(f"{c.instance}.mass ({g.lookup.reason or g.lookup.review_status})")
            continue
        m = ctx.as_number(g, "mass")
        if m is None:
            missing.append(f"{c.instance}.mass (not parseable)")
            continue
        known += m
    known = round(known, 6)
    if missing:
        return [result("R12", "configuration", Status.UNKNOWN,
                       f"partial sum {known:g} g of the documented masses; missing: {', '.join(missing)}", traces,
                       {"allocation_g": alloc, "partial_sum_g": known})]
    params = {"allocation_g": alloc, "sum_g": known}
    if known <= alloc + EPS:
        return [result("R12", "configuration", Status.PASS, f"sum {known:g} g <= allocation {alloc:g} g", traces, params)]
    return [result("R12", "configuration", Status.CONFLICT, f"sum {known:g} g > allocation {alloc:g} g", traces, params,
                   "reduce avionics mass or revise the allocation from sizing")]
