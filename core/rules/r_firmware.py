from __future__ import annotations

from .base import result
from .context import EngineContext
from .models import RuleResult
from .ports import NO_TARGET_HINT
from .status import Status


def r7(ctx: EngineContext) -> list[RuleResult]:
    fcs = ctx.fc_instances()
    if not fcs:
        return [result("R7", "configuration", Status.NA, "no flight controller in the configuration")]
    out = []
    for fc in fcs:
        claim = ctx.get(fc, "firmware_support")
        info = (f"; datasheet claim: {claim.lookup.value}" if claim.ok else "")
        board = ctx.board(fc)
        if board is None:                                               
            out.append(result("R7", fc, Status.UNKNOWN, f"{ctx.component_id(fc)} is not in the firmware table{info}",
                              [claim.trace]))
        elif not board.target_in_release:
            out.append(result("R7", fc, Status.CONFLICT, f"no target for {ctx.component_id(fc)} in "
                              f"{ctx.fw.release_tag}{info}",
                              [ctx.fw_trace("target_in_release", False, fc), claim.trace],
                              fix_hint="choose a flight controller with a target in the fixed release"))
        else:
            out.append(result("R7", fc, Status.PASS, f"target {board.target} in {ctx.fw.release_tag}{info}",
                              [ctx.fw_trace("target", board.target, fc), claim.trace]))
    return out


def r8(ctx: EngineContext) -> list[RuleResult]:
    out = []
    for link in ctx.config.data_links:
        fc, per = ctx.fc_end(link)
        svc = link.service
        inst = f"{per or link.to.instance}:{link.id}"
        decl = [ctx.cfg_trace("service", svc)]
        if fc is None:
            out.append(result("R8", inst, Status.UNKNOWN, "no flight-controller end: board build unknown", decl))
            continue
        board = ctx.board(fc)
        if board is None:
            out.append(result("R8", inst, Status.UNKNOWN, f"{ctx.component_id(fc)} is not in the firmware table", decl))
            continue
        if not board.target_in_release:                                 
            out.append(result("R8", inst, Status.UNKNOWN, "no board build: the board has no target in the release",
                              decl + [ctx.fw_trace("target_in_release", False, fc)], fix_hint=NO_TARGET_HINT))
            continue
        s = ctx.fw.services.get(svc)
        if s is None:
            out.append(result("R8", inst, Status.UNKNOWN, f"service {svc} is not in the firmware table (M3-1 C7)", decl))
            continue
        traces = decl + [ctx.fw_trace(f"services.{svc}.supported", s.supported)]
        if not s.supported:
            out.append(result("R8", inst, Status.CONFLICT, f"{svc} not supported in {ctx.fw.release_tag}", traces))
            continue
        families = sorted(name for name, pd in ctx.fw.peripheral_drivers.items() if svc in pd.services)
        in_release = [f for f in families if ctx.fw.peripheral_drivers[f].driver_in_release]
        traces += [ctx.fw_trace(f"peripheral_drivers.{f}.driver_in_release",
                                ctx.fw.peripheral_drivers[f].driver_in_release) for f in families]
        if not in_release:
            out.append(result("R8", inst, Status.CONFLICT, f"no driver family for {svc} in the release "
                              f"({', '.join(families) or 'none listed'})", traces))
        elif svc in board.services_excluded:
            out.append(result("R8", inst, Status.CONFLICT, f"{svc} is not built for {board.target}",
                              traces + [ctx.fw_trace("services_excluded", board.services_excluded, fc)],
                              fix_hint="use another service/peripheral or a board whose build includes the driver"))
        else:
            out.append(result("R8", inst, Status.PASS, f"{svc}: driver {', '.join(in_release)} in "
                              f"{ctx.fw.release_tag}, built for {board.target}", traces))
    return out
