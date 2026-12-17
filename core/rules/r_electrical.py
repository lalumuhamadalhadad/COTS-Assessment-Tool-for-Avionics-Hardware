from __future__ import annotations

from core.config_model.models import BATTERY

from .base import gate, result
from .context import EPS, EngineContext
from .models import RuleResult
from .status import Status


def _rail_name(source: str, rail: str | None) -> str:
    return f"{source}.{rail}" if rail else source


def _inside(dev: tuple[float, float], src: tuple[float, float], inclusive: bool) -> bool:
    if inclusive:
        return dev[0] <= src[0] + EPS and src[1] <= dev[1] + EPS
    return dev[0] < src[0] and src[1] < dev[1]


def r3(ctx: EngineContext) -> list[RuleResult]:
    out = []
    p = ctx.params
    bounds = "inclusive" if p.r3_inclusive else "strict"
    for pl in ctx.config.power_links:
        for load in pl.loads:
            inst = f"{load}<-{_rail_name(pl.source, pl.rail)}"
            dev = ctx.get(load, "supply_voltage")
            if pl.source == BATTERY:
                cells = ctx.config.settings.battery_cells
                extra = [ctx.cfg_trace("battery_cells", cells), ctx.param_trace("cell_voltage_min_v", p.cell_v_min),
                         ctx.param_trace("cell_voltage_max_v", p.cell_v_max)]
                stop = gate("R3", inst, [dev], extra)
                if stop:
                    out.append(stop)
                    continue
                traces = [dev.trace] + extra
                if ctx.is_cells(dev):                                  
                    rng = ctx.as_range(dev, "supply_voltage", cells=True)
                    if rng is None:
                        out.append(result("R3", inst, Status.UNKNOWN, "supply_voltage not parseable", traces))
                    elif _inside(rng, (cells, cells), p.r3_inclusive):
                        out.append(result("R3", inst, Status.PASS, f"{cells} cells within {rng[0]:g}..{rng[1]:g} S",
                                          traces, {"bounds": bounds}))
                    else:
                        out.append(result("R3", inst, Status.CONFLICT, f"{cells} cells outside {rng[0]:g}..{rng[1]:g} S",
                                          traces, {"bounds": bounds}, "use a battery with a cell count in the device range"))
                    continue
                src = (round(cells * p.cell_v_min, 9), round(cells * p.cell_v_max, 9))     
                params = {"bounds": bounds, "battery_v_min": src[0], "battery_v_max": src[1]}
            else:
                sg = ctx.get(pl.source, "bec_output_voltage")
                stop = gate("R3", inst, [dev, sg])
                if stop:
                    out.append(stop)
                    continue
                traces = [dev.trace, sg.trace]
                if ctx.is_cells(dev):
                    out.append(result("R3", inst, Status.UNKNOWN,
                                      "device rated in cells (S) on a non-battery source (M3-1 C3)", traces))
                    continue
                src = ctx.as_range(sg, "bec_output_voltage")
                if src is None:
                    out.append(result("R3", inst, Status.UNKNOWN, "bec_output_voltage not parseable", traces))
                    continue
                params = {"bounds": bounds}
            rng = ctx.as_range(dev, "supply_voltage")
            if rng is None:
                out.append(result("R3", inst, Status.UNKNOWN, "supply_voltage not parseable", traces))
            elif _inside(rng, src, p.r3_inclusive):
                out.append(result("R3", inst, Status.PASS,
                                  f"source {src[0]:g}..{src[1]:g} V within device {rng[0]:g}..{rng[1]:g} V", traces, params))
            else:
                out.append(result("R3", inst, Status.CONFLICT,
                                  f"source {src[0]:g}..{src[1]:g} V outside device {rng[0]:g}..{rng[1]:g} V", traces,
                                  params, "use a source within the device's supply range"))
    return out


def r4(ctx: EngineContext) -> list[RuleResult]:
    out = []
    mu = ctx.params.mu
    rails = [pl for pl in ctx.config.power_links if pl.source != BATTERY]
    for pl in ctx.config.power_links:
        name = _rail_name(pl.source, pl.rail)
        if pl.source == BATTERY:                                     
            out.append(result("R4", name, Status.NA, "battery source: the catalog has no battery current rating "
                              "(limitation, M3-1 C4)", [ctx.cfg_trace("power_link", "BATTERY")]))
            continue
        src = ctx.get(pl.source, "bec_output_current")
        loads = [ctx.get(ld, "load_current_a") for ld in pl.loads]
        traces = [src.trace] + [g.trace for g in loads] + [ctx.param_trace("mu", mu)]
        if src.na:
            out.append(result("R4", name, Status.NA, f"{pl.source}.bec_output_current not applicable", traces))
            continue
        missing = [g for g in [src, *loads] if g.missing]
        if missing:
            out.append(result("R4", name, Status.UNKNOWN, "missing or unreviewed evidence: " + ", ".join(
                f"{g.trace.component}.{g.trace.field} ({g.lookup.reason or g.lookup.review_status})" for g in missing),
                traces, {"mu": mu}))
            continue
        i_rail = ctx.as_number(src, "bec_output_current")
        amps = [0.0 if g.na else ctx.as_amps(g) for g in loads]        
        if i_rail is None or any(a is None for a in amps):
            out.append(result("R4", name, Status.UNKNOWN, "current value not parseable", traces, {"mu": mu}))
            continue
        total, limit = round(sum(amps), 9), round((1 - mu) * i_rail, 9)
        params = {"mu": mu, "i_rail_a": i_rail, "limit_a": limit, "sum_load_a": total}
        others = [_rail_name(r.source, r.rail) for r in rails if r is not pl]
        hint = (f"move a load to another rail ({', '.join(others)}) or use a higher-rated source" if others
                else "no alternative rail in this configuration (M1-R4); use a higher-rated source or add a rail")
        if total <= limit + EPS:
            out.append(result("R4", name, Status.PASS, f"sum {total:g} A <= (1-mu) x {i_rail:g} A = {limit:g} A",
                              traces, params))
        elif total <= i_rail + EPS:
            out.append(result("R4", name, Status.CHANGE, f"sum {total:g} A above (1-mu) x I_rail = {limit:g} A, "
                              f"within I_rail {i_rail:g} A", traces, params, hint))
        else:
            out.append(result("R4", name, Status.CONFLICT, f"sum {total:g} A > I_rail {i_rail:g} A", traces, params,
                              hint))
    return out
