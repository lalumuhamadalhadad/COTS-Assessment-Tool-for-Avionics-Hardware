
from __future__ import annotations

SERVICE_PROTOCOLS: dict[str, tuple[str, frozenset[str]]] = {
    "MAVLINK1": ("telemetry_protocols", frozenset({"MAVLINK"})),
    "MAVLINK2": ("telemetry_protocols", frozenset({"MAVLINK"})),
    "GPS_UART": ("telemetry_protocols", frozenset({"UBX", "NMEA"})),
    "DRONECAN_GPS": ("telemetry_protocols", frozenset({"DRONECAN"})),
    "RCIN_PPM": ("rc_input_protocols", frozenset({"PPM"})),
    "RCIN_IBUS": ("rc_input_protocols", frozenset({"IBUS"})),
    "RCIN_SBUS": ("rc_input_protocols", frozenset({"SBUS"})),
    "RCIN_DSM": ("rc_input_protocols", frozenset({"DSM"})),
    "RCIN_SRXL2": ("rc_input_protocols", frozenset({"SRXL2"})),
    "RCIN_CRSF": ("rc_input_protocols", frozenset({"CRSF", "ELRS"})),
    "RCIN_FPORT": ("rc_input_protocols", frozenset({"FPORT"})),
    "RCIN_GHST": ("rc_input_protocols", frozenset({"GHST"})),
}

R6_NOT_APPLICABLE = frozenset({"BATT_ANALOG", "BATT_DRONECAN", "BATT_I2C_INA2XX"})


def rc_services_for(tokens: frozenset[str]) -> list[str]:
    """RC services whose accepted tokens intersect the receiver's documented protocols."""
    return sorted(s for s, (fld, acc) in SERVICE_PROTOCOLS.items()
                  if fld == "rc_input_protocols" and tokens & acc)


FUNCTIONS = ("flight_control", "navigation", "compass", "telemetry", "rc_input", "power")
DEFAULT_FUNCTIONS: dict[str, frozenset[str]] = {
    "flight_controller": frozenset({"flight_control"}),
    "gnss": frozenset({"navigation"}),
    "telemetry_radio": frozenset({"telemetry"}),
    "rc_receiver": frozenset({"rc_input"}),
    "bec": frozenset({"power"}),
    "power_module": frozenset({"power"}),
}
