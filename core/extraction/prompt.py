"""ONE prompt for all models.

The only part that differs between models is INPUT_NOTES, which tells the
model how pages are delivered (native PDF, page images, or extracted text).
That difference is unavoidable and is recorded as the `input_mode` variable.

Bump PROMPT_VERSION every time you change anything in this file and note the
change in docs/prompt_changelog.md. Freeze it before running the test set.
"""
from __future__ import annotations

from .fields import FIELDS

PROMPT_VERSION = "v1.2"

SYSTEM_PROMPT = (
    "You are a careful technical data extractor for UAV/avionics component datasheets. "
    "You only report information that is explicitly written in the document. "
    "You never guess, infer from typical values, or use outside knowledge."
)

INPUT_NOTES = {
    "pdf_native": (
        "The datasheet is attached as a PDF file. Page numbers refer to the PHYSICAL page index of the "
        "PDF file, starting at 1 for the first page of the file (ignore printed page numbers in footers)."
    ),
    "page_images": (
        "The datasheet is given as page images. Each image is preceded by a label 'PAGE n'. Use that n as the "
        "page number (it is the physical PDF page index, starting at 1). You may see only part of the document; "
        "return null for anything not visible in these pages."
    ),
    "pdf_text": (
        "The datasheet is given as text extracted from the PDF. Each page starts with a marker '=== PAGE n ==='. "
        "Use that n as the page number. Tables may have lost their layout; only report a value if the text makes "
        "the association between the parameter and the value unambiguous. You may see only part of the document; "
        "return null for anything not visible in this text."
    ),
}

RULES = """\
RULES
1. Extract ONLY values explicitly stated in the document. If a field is not stated, set value, unit, page and evidence to null.
2. Do not convert units. Copy the number and write the unit exactly as the datasheet states it (e.g. mA stays mA).
3. Formats for "value":
   - range fields: "MIN..MAX" (e.g. "4.75..5.5", "-40..85"). A single value X is written "X..X". A typical/nominal value alone is NOT a range; use "X..X" only if the datasheet gives one operating value.
   - number fields: a single number (e.g. "50"). If several variants exist, use the one for the main product variant and mention the variant in the evidence.
   - integer fields: a whole number count (e.g. "4"). Count only what the document states or lists explicitly.
   - list fields: items separated by "; " (e.g. "SBUS; CRSF; PPM"). Include only items explicitly listed as supported.
   - dims fields: "L x W x H" in the stated unit (e.g. "38 x 38 x 12").
   - text fields: the exact name as written (e.g. "STM32H743").
4. "page": the page where the value is stated (see page-number note above).
5. "evidence": a short verbatim quote (max ~25 words) copied from that page that contains the value.
6. Prefer operating/recommended conditions over absolute maximum ratings, and operating temperature over storage temperature.
7. If the document covers several product variants, report the values of the first variant listed (or the one named in the title).
8. If several BEC/regulator outputs are listed, report the main 5 V BEC that powers the flight controller/peripherals.
   If the device itself is a BEC/regulator, report its first (primary) output.
9. Return ONLY a JSON object matching the schema. No markdown, no commentary.
"""


def field_block() -> str:
    lines = ["FIELDS TO EXTRACT (name | type | description | example value)"]
    for f in FIELDS:
        lines.append(f"- {f.name} | {f.ftype} | {f.description} | e.g. {f.examples}")
    return "\n".join(lines)


def output_skeleton() -> str:
    inner = ",\n".join(
        f'  "{f.name}": {{"value": ..., "unit": ..., "page": ..., "evidence": ...}}' for f in FIELDS)
    return "{\n  \"component_name\": ...,\n" + inner + "\n}"


def build_prompt(input_mode: str) -> str:
    if input_mode not in INPUT_NOTES:
        raise ValueError(f"unknown input_mode {input_mode!r}")
    return "\n\n".join([
        "TASK: Extract the specification fields below from the attached datasheet.",
        "PAGE NUMBERS: " + INPUT_NOTES[input_mode],
        RULES,
        field_block(),
        "OUTPUT JSON SHAPE (every field key must be present):\n" + output_skeleton(),
    ])


if __name__ == "__main__":
    import sys
    print(SYSTEM_PROMPT, "\n")
    print(build_prompt(sys.argv[1] if len(sys.argv) > 1 else "pdf_native"))
