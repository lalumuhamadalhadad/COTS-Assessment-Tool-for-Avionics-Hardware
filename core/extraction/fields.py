"""Field definitions for datasheet extraction.

Every field the compatibility rules need is defined here ONCE. The schema
(schema.py), the prompt (prompt.py) and the scorer (score.py) all read this
list, so changing a field here changes it everywhere.

Field types
-----------
range    numeric interval, written "MIN..MAX" (single value -> "X..X")
number   one numeric value
integer  a count (e.g. number of UART ports)
list     set of items, written "A; B; C"  (order does not matter)
dims     dimensions in mm, written "L x W x H" (order does not matter)
text     free text (e.g. MCU name), compared fuzzily

Run `python fields.py --markdown` to print the field table for the paper /
protocol document.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import sys


@dataclass(frozen=True)
class FieldSpec:
    name: str
    ftype: str
    unit: str | None
    description: str
    examples: str = ""
    aliases: dict = field(default_factory=dict)


RC_PROTOCOLS = {
    "sbus": "SBUS", "s.bus": "SBUS", "s-bus": "SBUS", "futaba sbus": "SBUS", "futaba s.bus": "SBUS",
    "crsf": "CRSF", "crossfire": "CRSF", "tbs crossfire": "CRSF",
    "ppm": "PPM", "cppm": "PPM", "ppm sum": "PPM",
    "dsm": "DSM", "dsm2": "DSM", "dsmx": "DSM", "spektrum": "DSM", "spektrum dsm": "DSM",
    "ibus": "IBUS", "i-bus": "IBUS", "flysky ibus": "IBUS",
    "elrs": "ELRS", "expresslrs": "ELRS",
    "fport": "FPORT", "f.port": "FPORT",
    "srxl": "SRXL", "srxl2": "SRXL2",
    "ghst": "GHST", "ghost": "GHST",
    "pwm": "PWM", "sumd": "SUMD", "xbus": "XBUS",
}
TELEMETRY_PROTOCOLS = {
    "mavlink": "MAVLINK", "mavlink1": "MAVLINK", "mavlink2": "MAVLINK", "mavlink v2": "MAVLINK",
    "crsf": "CRSF", "crossfire": "CRSF",
    "smartport": "SMARTPORT", "s.port": "SMARTPORT", "smart port": "SMARTPORT", "frsky smartport": "SMARTPORT",
    "fport": "FPORT", "ltm": "LTM", "msp": "MSP", "hott": "HOTT",
    "nmea": "NMEA", "nmea 0183": "NMEA", "ubx": "UBX", "rtcm": "RTCM", "rtcm 3": "RTCM", "rtcm3": "RTCM",
    "spi": "SPI", "i2c": "I2C",
    "dronecan": "DRONECAN", "uavcan": "DRONECAN", "can": "DRONECAN", "can bus": "DRONECAN", "cyphal": "CYPHAL",
    "blheli telemetry": "BLHELI_TELEMETRY", "kiss telemetry": "BLHELI_TELEMETRY", "esc telemetry": "BLHELI_TELEMETRY",
    "blheli32 telemetry": "BLHELI_TELEMETRY", "blheli32 esc telemetry": "BLHELI_TELEMETRY", "blheli_32 telemetry": "BLHELI_TELEMETRY",
    "blheli_32 esc telemetry": "BLHELI_TELEMETRY", "dshot telemetry": "BLHELI_TELEMETRY",
    "transparent serial": "TRANSPARENT_SERIAL", "transparent": "TRANSPARENT_SERIAL",
}
ESC_PROTOCOLS = {
    "pwm": "PWM", "oneshot": "ONESHOT125", "oneshot125": "ONESHOT125", "oneshot42": "ONESHOT42",
    "multishot": "MULTISHOT", "proshot": "PROSHOT", "proshot1000": "PROSHOT",
    "dshot": "DSHOT", "dshot150": "DSHOT150", "dshot300": "DSHOT300",
    "dshot600": "DSHOT600", "dshot1200": "DSHOT1200",
    "bidirectional dshot": "BIDIR_DSHOT", "bi-directional dshot": "BIDIR_DSHOT", "bdshot": "BIDIR_DSHOT",
    "uavcan": "DRONECAN", "dronecan": "DRONECAN",
}
CONNECTORS = {
    "jst-gh": "JST-GH", "jst gh": "JST-GH", "gh": "JST-GH", "jst_gh": "JST-GH",
    "jst-sh": "JST-SH", "jst sh": "JST-SH", "sh": "JST-SH",
    "jst-xh": "JST-XH", "jst xh": "JST-XH",
    "jst-ph": "JST-PH", "jst-zh": "JST-ZH",
    "xt60": "XT60", "xt60h": "XT60", "xt30": "XT30", "xt90": "XT90",
    "u.fl": "U.FL", "ufl": "U.FL", "ipex": "U.FL", "ipex1": "U.FL", "mhf1": "U.FL",
    "mmcx": "MMCX", "sma": "SMA", "rp-sma": "RP-SMA", "rpsma": "RP-SMA",
    "usb-c": "USB-C", "usb type-c": "USB-C", "type-c": "USB-C", "type c": "USB-C",
    "micro usb": "MICRO-USB", "micro-usb": "MICRO-USB",
    "solder pad": "SOLDER-PAD", "solder pads": "SOLDER-PAD", "pads": "SOLDER-PAD",
    "dupont": "DUPONT", "0.1in header": "DUPONT", "2.54mm header": "DUPONT",
    "molex clik-mate": "MOLEX-CLIKMATE", "clik-mate": "MOLEX-CLIKMATE",
    "df17": "DF17", "hirose df17": "DF17", "80-pin df17": "DF17",
    "microsd": "MICROSD", "micro sd": "MICROSD", "microsd card slot": "MICROSD",
}
FIRMWARE = {
    "px4": "PX4", "px4 autopilot": "PX4",
    "ardupilot": "ARDUPILOT", "arducopter": "ARDUPILOT", "arduplane": "ARDUPILOT", "apm": "ARDUPILOT",
    "betaflight": "BETAFLIGHT", "inav": "INAV", "emuflight": "EMUFLIGHT", "kiss": "KISS",
    "blheli_32": "BLHELI_32", "blheli32": "BLHELI_32", "blheli-32": "BLHELI_32",
    "blheli_s": "BLHELI_S", "blheli-s": "BLHELI_S", "bluejay": "BLUEJAY", "am32": "AM32",
    "sik": "SIK", "multipoint": "RFD_MULTIPOINT",
}


FIELDS: list[FieldSpec] = [
    FieldSpec("supply_voltage", "range", "V",
              "Allowed operating supply/input voltage range (NOT the absolute maximum rating).",
              "4.75..5.5 with unit 'V'; if only LiPo cell count is given, write 2..6 with unit 'S'"),
    FieldSpec("max_continuous_current", "number", "A",
              "Maximum continuous current: continuous current rating (ESC/power module) or maximum current consumption (other devices).",
              "50"),
    FieldSpec("burst_current", "number", "A",
              "Maximum burst/peak current (typically ESC or power module); put its duration in the evidence.",
              "55"),
    FieldSpec("logic_level", "number", "V",
              "Signal I/O logic voltage level (e.g. UART/PWM at 3.3 V or 5 V).",
              "3.3"),
    FieldSpec("uart_count", "integer", None,
              "Number of UART/serial ports available to the user.",
              "5"),
    FieldSpec("i2c_count", "integer", None,
              "Number of I2C ports/buses available to the user.",
              "2"),
    FieldSpec("can_count", "integer", None,
              "Number of CAN ports/buses (including DroneCAN/UAVCAN).",
              "2"),
    FieldSpec("rc_input_protocols", "list", None,
              "Supported RC receiver protocols (SBUS, CRSF, PPM, DSM, IBUS, ELRS, FPORT, SRXL2, GHST, ...).",
              "SBUS; CRSF; PPM", RC_PROTOCOLS),
    FieldSpec("telemetry_protocols", "list", None,
              "Supported telemetry/data protocols (MAVLink, CRSF, SmartPort, NMEA, UBX, RTCM, ESC telemetry, ...).",
              "MAVLink; NMEA", TELEMETRY_PROTOCOLS),
    FieldSpec("esc_protocols", "list", None,
              "Supported motor/ESC signal protocols (PWM, Oneshot125, Multishot, DShot150/300/600/1200, DroneCAN, ...).",
              "PWM; DShot300; DShot600", ESC_PROTOCOLS),
    FieldSpec("default_baud_rate", "number", "bps",
              "Default baud rate of the main serial interface.",
              "57600"),
    FieldSpec("bec_output_voltage", "range", "V",
              "Output voltage of the BEC/regulator that powers other devices (NOT the input voltage).",
              "5..5   or   5..12 if adjustable"),
    FieldSpec("bec_output_current", "number", "A",
              "Maximum output current of the BEC/regulator.",
              "3"),
    FieldSpec("operating_temperature", "range", "°C",
              "Operating temperature range (NOT storage temperature).",
              "-40..85"),
    FieldSpec("mass", "number", "g",
              "Mass/weight of the device.",
              "15.8"),
    FieldSpec("dimensions", "dims", "mm",
              "Physical dimensions (length x width x height). If only two are stated, give two.",
              "38 x 38 x 12"),
    FieldSpec("connector_types", "list", None,
              "Connector types used to attach external components: peripheral ports, power, USB, antenna (JST-GH, JST-SH, XT60, U.FL, SMA, USB-C, solder pads, ...). Exclude internal module-to-carrier-board connectors.",
              "JST-GH; USB-C", CONNECTORS),
    FieldSpec("firmware_support", "list", None,
              "Firmware/autopilot stacks explicitly stated as supported (PX4, ArduPilot, Betaflight, INAV, BLHeli_32, AM32, SiK, ...).",
              "PX4; ArduPilot", FIRMWARE),
    FieldSpec("main_processor", "text", None,
              "Main processor/MCU/chipset (exact part name as written).",
              "STM32H743"),
    FieldSpec("rf_frequency_range", "range", "MHz",
              "RF operating frequency range (telemetry radio, receiver, GNSS). For a single frequency write X..X.",
              "902..928"),
]

FIELD_BY_NAME = {f.name: f for f in FIELDS}
FIELD_NAMES = [f.name for f in FIELDS]


REVIEW_FIELDS: list[FieldSpec] = [
    FieldSpec("load_current_a", "number", "A",
              "Current the device itself draws as a load on its supply rail (NOT a current-sensor, ESC or BEC rating). Used by R4.",
              "0.25"),
    FieldSpec("hardware_revision", "text", None,
              "Hardware revision / version identifier of the device as written in the document. Used by A2.",
              "Rev C"),
    FieldSpec("firmware_version", "text", None,
              "Firmware version shipped with or required by the device, as written in the document. Used by A2.",
              "v1.2.3"),
    FieldSpec("link_authentication", "text", None,
              "Authentication or access control of the external link (pairing, binding phrase, key/encryption), as written. Used by A6.",
              "AES-128 encryption with network ID"),
    FieldSpec("logic_5v_tolerant", "boolean", None,
              "Signal inputs are explicitly stated as 5 V tolerant. not_documented is treated as NOT tolerant by R5.",
              "true"),
]

REVIEW_FIELD_BY_NAME = {f.name: f for f in REVIEW_FIELDS}
REVIEW_FIELD_NAMES = [f.name for f in REVIEW_FIELDS]
ALL_FIELD_NAMES = FIELD_NAMES + REVIEW_FIELD_NAMES
assert not set(FIELD_NAMES) & set(REVIEW_FIELD_NAMES), "review field names must not reuse extraction field names"


def markdown_table() -> str:
    rows = ["| # | Field | Type | Canonical unit | Description | Format example |",
            "|---|---|---|---|---|---|"]
    for i, f in enumerate(FIELDS, 1):
        rows.append(f"| {i} | `{f.name}` | {f.ftype} | {f.unit or '-'} | {f.description} | `{f.examples}` |")
    return "\n".join(rows)


if __name__ == "__main__":
    if "--markdown" in sys.argv:
        print(markdown_table())
    else:
        print(f"{len(FIELDS)} fields:", ", ".join(FIELD_NAMES))
