from __future__ import annotations

from .base import gate, result
from .context import EngineContext
from .models import RuleResult
from .status import Status
from .vocab import R6_NOT_APPLICABLE, SERVICE_PROTOCOLS


def r5(ctx: EngineContext) -> list[RuleResult]:
    out = []
    for link in ctx.config.data_links:
        if link.interface not in ("UART", "PWM"):
            continue
        a, b = link.from_.instance, link.to.instance
        ga, gb = ctx.get(a, "logic_level"), ctx.get(b, "logic_level")
        stop = gate("R5", link.id, [ga, gb])
        if stop:
            out.append(stop)
            continue
        va, vb = ctx.as_number(ga, "logic_level"), ctx.as_number(gb, "logic_level")
        traces = [ga.trace, gb.trace]
        if va is None or vb is None:
            out.append(result("R5", link.id, Status.UNKNOWN, "logic_level not parseable", traces))
            continue
        if abs(va - vb) < 1e-6:
            out.append(result("R5", link.id, Status.PASS, f"both {va:g} V", traces))
            continue
        low = a if va < vb else b
        tol = ctx.get(low, "logic_5v_tolerant")
        traces.append(tol.trace)
        levels = f"{a} {va:g} V, {b} {vb:g} V"
        if tol.ok and tol.lookup.value is True:
            out.append(result("R5", link.id, Status.PASS, f"{levels}; {low} documented 5 V tolerant", traces))
        elif tol.ok or tol.na or tol.lookup.reason == "field not_documented":     
            why = ("documented not tolerant" if tol.ok else
                   "not applicable, treated as not tolerant (M3-1 C5)" if tol.na else
                   "not documented, treated as not tolerant (M1-R5)")
            out.append(result("R5", link.id, Status.CHANGE, f"{levels}; {low} 5 V tolerance {why}", traces,
                              fix_hint="add a logic level shifter"))
        else:                                                           
            out.append(result("R5", link.id, Status.UNKNOWN,
                              f"{levels}; {low}.logic_5v_tolerant {tol.lookup.reason or 'missing'}", traces))
    return out


def r6(ctx: EngineContext) -> list[RuleResult]:
    out = []
    for link in ctx.config.data_links:
        fc, per = ctx.fc_end(link)
        svc = link.service
        decl = [ctx.cfg_trace("service", svc), ctx.cfg_trace("interface", link.interface)]
        if fc is None:
            out.append(result("R6", link.id, Status.NA, "not a flight-controller-peripheral link", decl))
            continue
        if svc in R6_NOT_APPLICABLE:                               
            out.append(result("R6", link.id, Status.NA, f"{svc}: battery monitor, no protocol to match (M3-1 C6e)", decl))
            continue
        s = ctx.fw.services.get(svc)
        if s is None:
            out.append(result("R6", link.id, Status.UNKNOWN, f"service {svc} is not in the firmware table (M3-1 C7)", decl))
            continue
        fw = [ctx.fw_trace(f"services.{svc}.supported", s.supported)]
        if not s.supported:
            out.append(result("R6", link.id, Status.CONFLICT, f"{svc} not supported in the fixed release", decl + fw))
            continue
        if svc not in SERVICE_PROTOCOLS:
            out.append(result("R6", link.id, Status.UNKNOWN, f"no R6 vocabulary entry for {svc}", decl + fw))
            continue
        field, accepted = SERVICE_PROTOCOLS[svc]
        g = ctx.get(per, field)
        stop = gate("R6", link.id, [g], decl + fw)
        if stop:
            out.append(stop)
            continue
        tokens = ctx.as_set(g, field)
        traces = [g.trace] + decl + fw
        if not tokens & accepted:
            out.append(result("R6", link.id, Status.CONFLICT,
                              f"{per} lists {', '.join(sorted(tokens)) or 'nothing'}; {svc} needs one of "
                              f"{', '.join(sorted(accepted))}", traces))
            continue
        proto = f"{svc} matched by {', '.join(sorted(tokens & accepted))}"
        if link.interface != "UART":
            out.append(result("R6", link.id, Status.PASS, f"{proto}; baud not checked ({link.interface})", traces))
            continue
        bd = ctx.get(per, "default_baud_rate")
        traces = traces + [bd.trace, ctx.cfg_trace("baud", link.baud)]
        if bd.na:                                                     
            out.append(result("R6", link.id, Status.PASS, f"{proto}; baud not applicable", traces))
        elif bd.missing:
            out.append(result("R6", link.id, Status.UNKNOWN,
                              f"{proto}; {per}.default_baud_rate {bd.lookup.reason or 'missing'} (M3-1 C6d)", traces))
        elif link.baud is None:                                       
            out.append(result("R6", link.id, Status.UNKNOWN, f"{proto}; link baud not set in the configuration "
                              "(M3-1 C6c)", traces))
        else:
            dev = ctx.as_number(bd, "default_baud_rate")
            if dev is None:
                out.append(result("R6", link.id, Status.UNKNOWN, "default_baud_rate not parseable", traces))
            elif abs(dev - link.baud) < 0.5:
                out.append(result("R6", link.id, Status.PASS, f"{proto}; baud {link.baud}", traces))
            else:
                port = ctx.endpoint(link, fc).port
                out.append(result("R6", link.id, Status.CHANGE, f"{proto}; link baud {link.baud} != device {dev:g}",
                                  traces, fix_hint=f"set {port}_BAUD to match {dev:g} bps"))
    return out
