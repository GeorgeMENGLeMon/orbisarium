"""Strict provider schema with the unchanged provider-neutral answer wire shape."""
from pydantic import BaseModel, ConfigDict, Field

from getinfo.ai_tools.answers import ResearchAnswer


class PlainSourceRef(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    record: str
    path: str


class TransformedSourceRef(PlainSourceRef):
    transform: str


class CodexResearchAnswer(ResearchAnswer):
    sourceRefs: list[PlainSourceRef | TransformedSourceRef] = Field(max_length=100)
    limitations: list[str] = Field(max_length=50)
