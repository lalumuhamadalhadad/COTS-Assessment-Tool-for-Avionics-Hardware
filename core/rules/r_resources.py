from __future__ import annotations

from collections import defaultdict

from .base import result
from .context import EngineContext
from .models import RuleResult
from .ports import NO_TARGET_HINT
from .status import Status


def _fc_links(ctx: EngineContext, fc: str):
    for link in ctx.config.data_links:
        f, _ = ctx.fc_end(link)
        if f == fc:
            yield link, ctx.endpoint(link, fc).port


def _no_target(ctx, rule, inst, fc):
    board = ctx.board(fc)
    if board is None:
        return result(rule, inst, Status.UNKNOWN, f"{ctx.component_id(fc)} is not in the firmware table")
    if not board.target_in_release:                                     
        return result(rule, inst, Status.UNKNOWN, "no port data: the board has no target in the release",
                      [ctx.fw_trace("target_in_release", False, fc)], fix_hint=NO_TARGET_HINT)
    return None


def r9(ctx: EngineContext) -> list[RuleResult]:
    out = []
    for fc in ctx.fc_instances():
        stop = _no_target(ctx, "R9", fc, fc)
        if stop:
            out.append(stop)
            continue
        board = ctx.board(fc)
        links = list(_fc_links(ctx, fc))
        need = {"UART": sum(1 for l, p in links if l.interface == "UART" and p.startswith("SERIAL")),
                "CAN": int(any(l.interface == "CAN" for l, _ in links)),       
                "I2C": int(any(l.interface == "I2C" for l, _ in links))}
        uart_ports = [sp for sp in board.serial_ports if sp.interface == "UART"]
        cap = {"UART": sum(1 for sp in uart_ports if sp.usable), "CAN": board.can_ports, "I2C": board.i2c_ports}
        traces = [ctx.fw_trace("usable_uart_ports", cap["UART"], fc), ctx.fw_trace("can_ports", cap["CAN"], fc),
                  ctx.fw_trace("i2c_ports", cap["I2C"], fc)] + [ctx.cfg_trace(f"need_{k.lower()}", v)
                                                                  for k, v in need.items()]
        ds = ctx.get(fc, "uart_count")                                  
        warn = ""
        if ds.ok:
            traces.append(ds.trace)
            n = ctx.as_number(ds, "uart_count")
            if n is not None and int(n) != len(uart_ports):
                warn = f"; warning: datasheet uart_count {int(n)} != {len(uart_ports)} UART ports in the firmware table"
        over = [k for k in need if need[k] > cap[k]]
        summary = ", ".join(f"{k} {need[k]}/{cap[k]}" for k in need)
        params = {f"need_{k.lower()}": need[k] for k in need} | {f"cap_{k.lower()}": cap[k] for k in cap}
        if over:
            out.append(result("R9", fc, Status.CONFLICT, f"not enough ports: {summary}{warn}", traces, params,
                              "choose a flight controller with more ports or remove a connection"))
        else:
            out.append(result("R9", fc, Status.PASS, f"needed/available: {summary}{warn}", traces, params))
    return out


def r10(ctx: EngineContext) -> list[RuleResult]:
    out = []
    for fc in ctx.fc_instances():
        by_port = defaultdict(list)
        for link, port in _fc_links(ctx, fc):
            if port.startswith("SERIAL"):                               
                by_port[port].append(link)
        if not by_port:
            continue
        board = ctx.board(fc)
        for port in sorted(by_port, key=lambda p: int(p[6:])):
            inst = f"{fc}.{port}"
            stop = _no_target(ctx, "R10", inst, fc)
            if stop:
                out.append(stop)
                continue
            links = by_port[port]
            decl = [ctx.cfg_trace("service", l.service, l.id) for l in links]
            sp = next((p for p in board.serial_ports if p.port == port), None)
            if sp is None:
                out.append(result("R10", inst, Status.CONFLICT, f"{port} does not exist on {board.target}", decl,
                                  fix_hint="use a serial port of this board"))
                continue
            if not sp.usable:
                out.append(result("R10", inst, Status.CONFLICT, f"{port} ({sp.label}) is not usable on {board.target}"
                                  + (f": {sp.note}" if sp.note else ""),
                                  decl + [ctx.fw_trace(f"{port}.usable", False, fc)],
                                  fix_hint="use a usable serial port"))
                continue
            unknown = [l.service for l in links if l.service not in ctx.fw.services]
            if unknown:
                out.append(result("R10", inst, Status.UNKNOWN, f"service(s) not in the firmware table: "
                                  f"{', '.join(unknown)}", decl))
                continue
            occupying = [l for l in links if l.interface == "UART" and ctx.fw.services[l.service].exclusive_port]
            traces = decl + [ctx.fw_trace(f"services.{l.service}.exclusive_port", True) for l in occupying]
            if len(occupying) <= 1:
                out.append(result("R10", inst, Status.PASS,
                                  f"{port}: {occupying[0].service if occupying else 'no exclusive service'}", traces))
                continue
            used = set(by_port)
            free = [p.port for p in board.serial_ports if p.interface == "UART" and p.usable and p.port not in used]
            names = ", ".join(f"{l.service} ({l.id})" for l in occupying)
            if free:
                out.append(result("R10", inst, Status.CHANGE, f"{len(occupying)} services on {port}: {names}", traces,
                                  {"free_ports": ", ".join(free)},
                                  f"move {occupying[1].service} to {free[0]} (one SERIALn_PROTOCOL per port)"))
            else:
                out.append(result("R10", inst, Status.CONFLICT, f"{len(occupying)} services on {port}: {names}; no "
                                  "free usable UART", traces,
                                  fix_hint="choose a flight controller with more UARTs or remove a service"))
    return out
