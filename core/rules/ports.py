from __future__ import annotations

import re

from .context import EngineContext
from .models import InputTrace

NO_TARGET_HINT = "see R7: choose a flight controller with a target in the fixed firmware release"


def port_interface(ctx: EngineContext, fc: str, port: str) -> tuple[str | None, str, list[InputTrace], str]:
    """(interface or None, reason if None, traces, fix_hint)."""
    board = ctx.board(fc)
    if board is None:
        return None, f"{fc} ({ctx.component_id(fc)}) is not in the firmware table", [], ""
    if not board.target_in_release:
        return None, "no port data: the board has no target in the release", \
            [ctx.fw_trace("target_in_release", False, fc)], NO_TARGET_HINT
    m = re.fullmatch(r"(SERIAL|CAN|I2C)(\d+)|RCIN|BATT\d", port)
    if not m:
        return None, f"port {port!r} is not a firmware-table port name", [], ""
    if port == "RCIN":
        return "RCIN", "", [ctx.fw_trace("rc_input_pin", "RCIN", fc)], ""
    if port.startswith("BATT"):                                         
        bi = next((b for b in board.battery_inputs if b.port == port), None)
        if bi is None:
            return None, f"{port} is not a battery input of {board.target}", [], ""
        return "ANALOG", "", [ctx.fw_trace(f"battery_inputs.{port}", f"volt_pin {bi.volt_pin}, curr_pin {bi.curr_pin}",
                                           fc)], ""
    kind, n = m.group(1), int(m.group(2))
    if kind == "SERIAL":
        sp = next((p for p in board.serial_ports if p.port == port), None)
        if sp is None:
            return None, f"{port} is not a serial port of {board.target}", [], ""
        return sp.interface, "", [ctx.fw_trace(f"{port}.interface", sp.interface, fc)], ""
    count = board.can_ports if kind == "CAN" else board.i2c_ports
    field = "can_ports" if kind == "CAN" else "i2c_ports"
    if 1 <= n <= count:
        return kind, "", [ctx.fw_trace(field, count, fc)], ""
    return None, f"{port} exceeds {field} = {count} of {board.target}", [ctx.fw_trace(field, count, fc)], ""
