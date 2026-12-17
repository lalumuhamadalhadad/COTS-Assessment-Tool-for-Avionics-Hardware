"""Default applicability per component type: the single code copy of REVIEW_GUIDE.md §6 (M2-9, amendment A2).

`NA` = default not_applicable for that type, `.` = review normally. Column order = COLUMNS.
"""
from __future__ import annotations

from core.extraction.fields import FIELD_NAMES, REVIEW_FIELD_NAMES

COLUMNS: tuple[str, ...] = ("flight_controller", "gnss", "telemetry_radio", "rc_receiver", "bec", "power_module")

_NA, _R = "NA", "."
TABLE: dict[str, tuple[str, ...]] = {
    "supply_voltage":        (_R,  _R,  _R,  _R,  _R,  _R),
    "max_continuous_current": (_R, _R,  _R,  _R,  _R,  _R),
    "burst_current":         (_NA, _NA, _NA, _NA, _R,  _R),
    "logic_level":           (_R,  _R,  _R,  _R,  _NA, _NA),
    "uart_count":            (_R,  _R,  _R,  _R,  _NA, _NA),
    "i2c_count":             (_R,  _R,  _NA, _NA, _NA, _R),
    "can_count":             (_R,  _R,  _NA, _NA, _NA, _R),
    "rc_input_protocols":    (_R,  _NA, _NA, _R,  _NA, _NA),
    "telemetry_protocols":   (_R,  _R,  _R,  _R,  _NA, _R),
    "esc_protocols":         (_R,  _NA, _NA, _NA, _NA, _NA),
    "default_baud_rate":     (_R,  _R,  _R,  _R,  _NA, _NA),
    "bec_output_voltage":    (_R,  _NA, _NA, _NA, _R,  _R),
    "bec_output_current":    (_R,  _NA, _NA, _NA, _R,  _R),
    "operating_temperature": (_R,  _R,  _R,  _R,  _R,  _R),
    "mass":                  (_R,  _R,  _R,  _R,  _R,  _R),
    "dimensions":            (_R,  _R,  _R,  _R,  _R,  _R),
    "connector_types":       (_R,  _R,  _R,  _R,  _R,  _R),
    "firmware_support":      (_R,  _R,  _R,  _R,  _NA, _NA),
    "main_processor":        (_R,  _R,  _R,  _R,  _NA, _NA),
    "rf_frequency_range":    (_NA, _R,  _R,  _R,  _NA, _NA),
    "load_current_a":        (_R,  _R,  _R,  _R,  _NA, _NA),
    "hardware_revision":     (_R,  _R,  _R,  _R,  _R,  _R),
    "firmware_version":      (_R,  _R,  _R,  _R,  _NA, _NA),
    "link_authentication":   (_NA, _NA, _R,  _R,  _NA, _NA),
    "logic_5v_tolerant":     (_R,  _R,  _R,  _R,  _NA, _NA),
}
assert list(TABLE) == [*FIELD_NAMES, *REVIEW_FIELD_NAMES], "table rows must be the 25 fields in field order"

DEFAULT_NA: dict[str, frozenset[str]] = {
    t: frozenset(f for f, row in TABLE.items() if row[i] == _NA) for i, t in enumerate(COLUMNS)
}


def is_default_na(component_type: str, field: str) -> bool:
    return field in DEFAULT_NA[component_type]
