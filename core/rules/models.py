from __future__ import annotations
from typing import Any, Literal, Optional, Union
from pydantic import BaseModel, ConfigDict, Field
from .status import RULE_ID_RE, Status


class InputTrace(BaseModel):
    
    model_config = ConfigDict(extra="forbid")

    source: Literal["catalog", "firmware_ref", "configuration", "config"] = "catalog"
    component: Optional[str] = None          
    field: str
    value: Any = None
    unit: Optional[str] = None
    pages: list[int] = Field(default_factory=list)
    evidence: Optional[str] = None
    review_status: Optional[str] = None


class RuleResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule: str = Field(pattern=RULE_ID_RE)
    instance: str
    status: Status
    message: str
    inputs: list[InputTrace] = Field(default_factory=list)
    parameters: dict[str, Union[float, int, str, bool]] = Field(default_factory=dict)
    fix_hint: str = ""
