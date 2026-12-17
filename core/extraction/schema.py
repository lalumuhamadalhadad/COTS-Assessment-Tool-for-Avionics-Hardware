"""Pydantic schema for one extraction result.

Every field has the same shape (value, unit, page, evidence) so that the
SAME schema can be enforced on every model (Gemini response_schema, Ollama
`format`, OpenAI-compatible JSON mode) and validated identically afterwards.
Type-specific parsing (ranges, lists, unit conversion) happens in score.py.
"""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, create_model

from .fields import FIELDS


class FieldValue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: Optional[str] = Field(
        None, description="Value exactly as defined by the field format; null if not stated in the datasheet.")
    unit: Optional[str] = Field(
        None, description="Unit as written in the datasheet (e.g. V, mA, g, mm, bps, MHz, °C); null if unitless or value is null.")
    page: Optional[int] = Field(
        None, description="1-based physical PDF page number where the value is stated; null if value is null.")
    evidence: Optional[str] = Field(
        None, description="Short verbatim quote (max ~25 words) from the datasheet supporting the value; null if value is null.")


_field_defs = {
    f.name: (FieldValue, Field(..., description=f"{f.description} Format: {f.examples}"))
    for f in FIELDS
}

ExtractionResult = create_model(
    "ExtractionResult",
    __config__=ConfigDict(extra="forbid"),
    component_name=(Optional[str], Field(None, description="Product/part name as written on the datasheet.")),
    **_field_defs,
)


def empty_result() -> dict:
    """All-null result (used when merging chunked outputs)."""
    return {"component_name": None, **{f.name: FieldValue().model_dump() for f in FIELDS}}


def json_schema() -> dict:
    return ExtractionResult.model_json_schema()


if __name__ == "__main__":
    import json
    print(json.dumps(json_schema(), indent=2)[:1500], "...")


def inline_schema(drop_keys: tuple = ("title",)) -> dict:
    """JSON schema with all $ref resolved inline (some APIs reject $ref/$defs)."""
    import copy
    full = copy.deepcopy(json_schema())
    defs = full.pop("$defs", {})

    def resolve(node):
        if isinstance(node, dict):
            if "$ref" in node:
                name = node["$ref"].split("/")[-1]
                return resolve(copy.deepcopy(defs[name]))
            return {k: resolve(v) for k, v in node.items() if k not in drop_keys}
        if isinstance(node, list):
            return [resolve(x) for x in node]
        return node

    return resolve(full)
