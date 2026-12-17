from __future__ import annotations

from .base import gate, result
from .context import EngineContext
from .models import RuleResult
from .ports import port_interface
from .status import Status
from .vocab import rc_services_for

COUNT_FIELD = {"UART": "uart_count", "CAN": "can_count", "I2C": "i2c_count"}


def r1(ctx: EngineContext) -> list[RuleResult]:
    out = []
    for link in ctx.config.data_links:
        a, b = link.from_, link.to
        plan = [ctx.cfg_trace("connector", a.connector, a.instance), ctx.cfg_trace("connector", b.connector, b.instance)]
        if not a.connector or not b.connector:
            out.append(result("R1", link.id, Status.UNKNOWN, "connector not specified in the plan (M3-1 C1)", plan))
            continue
        ga, gb = ctx.get(a.instance, "connector_types"), ctx.get(b.instance, "connector_types")
        stop = gate("R1", link.id, [ga, gb], plan)
        if stop:
            out.append(stop)
            continue
        traces = [ga.trace, gb.trace] + plan
        ca, cb = ctx.canonical_connector(a.connector), ctx.canonical_connector(b.connector)
        for inst, c, g in ((a.instance, ca, ga), (b.instance, cb, gb)):
            if c is None or c not in ctx.as_set(g, "connector_types"):
                out.append(result("R1", link.id, Status.UNKNOWN,
                                  f"connector {c or '?'} is not among the documented connector_types of {inst}", traces))
                break
        else:
            if ca == cb == "SOLDER-PAD":
                out.append(result("R1", link.id, Status.PASS, "both ends are solder pads: wires soldered on both "
                                  "sides (M3-1 C1)", traces))
            elif ca == cb:
                out.append(result("R1", link.id, Status.PASS, f"both ends {ca}", traces))
            elif link.harness is not None:                                
                out.append(_r1_harness(ctx, link, ca, cb, traces))
            elif "SOLDER-PAD" in (ca, cb):
                out.append(result("R1", link.id, Status.CHANGE, f"{ca} to {cb}", traces,
                                  fix_hint="solder a cable with the matching connector to the pads"))
            else:
                out.append(result("R1", link.id, Status.CHANGE, f"{ca} to {cb}", traces,
                                  fix_hint=f"use an adapter cable {ca}-{cb}"))
    return out


def _r1_harness(ctx: EngineContext, link, ca: str, cb: str, traces) -> RuleResult:
    """Different connectors with a declared harness (D13). Reached only after the Unknown gates of R1."""
    h = link.harness
    traces = traces + [ctx.cfg_trace("harness", h.model_dump(mode="json"))]
    if h.source is not None:
        in_config = {c.component.split("@")[0] for c in ctx.config.components}
        if h.source.component not in in_config:
            return result("R1", link.id, Status.UNKNOWN,
                          f"harness source {h.source.component} not found among the configuration's components", traces)
    ends = [ctx.known_connector(e) for e in h.ends]
    bad = [raw for raw, c in zip(h.ends, ends) if c is None]
    if bad:
        return result("R1", link.id, Status.CHANGE, f"harness end {', '.join(bad)} not recognised", traces,
                      fix_hint=f"use a harness with {ca} and {cb} ends")
    if sorted(ends) != sorted([ca, cb]):
        return result("R1", link.id, Status.CHANGE,
                      f"declared harness {ends[0]}–{ends[1]} does not match link ends {ca}–{cb}", traces,
                      fix_hint=f"use a harness with {ca} and {cb} ends")
    msg = f"{ca} to {cb} via declared harness: {h.description}"
    if h.assumption:
        msg += " (assumption, no documented source)"
    return result("R1", link.id, Status.PASS, msg, traces)


def harness_assumptions(ctx: EngineContext, results: list[RuleResult]) -> list[str]:
    """Link ids whose R1 Pass rests on a harness declared as an assumption (A1 detail, report warning)."""
    passed = {r.instance for r in results if r.rule == "R1" and r.status is Status.PASS}
    return sorted(l.id for l in ctx.config.data_links
                  if l.harness is not None and l.harness.assumption and l.id in passed
                  and ctx.canonical_connector(l.from_.connector) != ctx.canonical_connector(l.to.connector))


def r2(ctx: EngineContext) -> list[RuleResult]:
    out = []
    for link in ctx.config.data_links:
        fc, per = ctx.fc_end(link)
        decl = ctx.cfg_trace("interface", link.interface)
        if fc is None:
            out.append(result("R2", link.id, Status.UNKNOWN,
                              "no flight-controller end: the interface cannot be checked against the firmware table",
                              [decl]))
            continue
        port = ctx.endpoint(link, fc).port
        fc_if, reason, fw_traces, hint = port_interface(ctx, fc, port)
        traces = fw_traces + [decl]
        if fc_if is None:
            out.append(result("R2", link.id, Status.UNKNOWN, reason, traces, fix_hint=hint))
            continue
        if fc_if != link.interface:
            out.append(result("R2", link.id, Status.CONFLICT,
                              f"FC port {port} is {fc_if}, the link declares {link.interface}", traces))
            continue
        if link.interface in COUNT_FIELD:                                  
            g = ctx.get(per, COUNT_FIELD[link.interface])
            stop = gate("R2", link.id, [g], traces)
            if stop:
                out.append(stop)
                continue
            n = ctx.as_number(g, COUNT_FIELD[link.interface])
            if n is None:
                out.append(result("R2", link.id, Status.UNKNOWN, f"{per}.{g.trace.field} not parseable", [g.trace] + traces))
            elif n >= 1:
                out.append(result("R2", link.id, Status.PASS, f"{link.interface} on both ends", [g.trace] + traces))
            else:
                out.append(result("R2", link.id, Status.CONFLICT, f"{per} documents no {link.interface} port",
                                  [g.trace] + traces))
        elif link.interface in ("RCIN", "PWM"):
            g = ctx.get(per, "rc_input_protocols")
            stop = gate("R2", link.id, [g], traces)
            if stop:
                out.append(stop)
                continue
            tokens = ctx.as_set(g, "rc_input_protocols")
            ok = [s for s in rc_services_for(tokens)
                  if s in ctx.fw.services and ctx.fw.services[s].supported
                  and link.interface in ctx.fw.services[s].interfaces]
            fw_ok = [ctx.fw_trace(f"services.{s}.interfaces", ctx.fw.services[s].interfaces) for s in ok]
            if ok:
                out.append(result("R2", link.id, Status.PASS,
                                  f"{per} documents {', '.join(sorted(tokens))}; {link.interface}-capable service(s): "
                                  f"{', '.join(ok)}", [g.trace] + traces + fw_ok))
            else:
                out.append(result("R2", link.id, Status.CONFLICT,
                                  f"none of {per}'s documented protocols ({', '.join(sorted(tokens)) or 'none'}) has a "
                                  f"firmware service on {link.interface}", [g.trace] + traces))
        elif link.interface == "ANALOG":
            g = ctx.get(per, "telemetry_protocols")
            tr = [g.trace] + traces
            if g.na:                                    
                out.append(result("R2", link.id, Status.CONFLICT,
                                  f"{per}: component has no sense output (telemetry_protocols not applicable), but the "
                                  f"plan connects it to the analog battery input {port}", tr,
                                  fix_hint="connect a power module with an analog voltage/current output"))
            elif g.missing:
                out.append(result("R2", link.id, Status.UNKNOWN, f"{per}.telemetry_protocols "
                                  f"{g.lookup.reason or g.lookup.review_status}: output type not documented", tr))
            else:
                tokens = ctx.as_set(g, "telemetry_protocols")
                if "ANALOG" in tokens:
                    out.append(result("R2", link.id, Status.PASS, f"{per} documents an analog output; FC {port} is "
                                      "an analog battery input", tr))
                else:
                    out.append(result("R2", link.id, Status.CONFLICT,
                                      f"{per} documents only {', '.join(sorted(tokens))} output, FC {port} is analog", tr,
                                      fix_hint="use a digital battery-monitor service/port or an analog power module"))
        else:
            out.append(result("R2", link.id, Status.UNKNOWN,
                              f"peripheral-side {link.interface} interface cannot be checked from the catalog", traces))
    return out
