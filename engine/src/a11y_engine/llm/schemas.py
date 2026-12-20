"""JSON schemas for the judgment steps. Answers are drafts; a person checks every one."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class AltTextDraft(BaseModel):
    decorative: bool = Field(description="True if the picture adds no information")
    alt_text: str = Field(max_length=300, description="Empty when decorative")
    confidence: Literal["low", "medium", "high"]


class ReadingOrderCheck(BaseModel):
    order_ok: bool
    problem_block_ids: list[str] = Field(default_factory=list)
    reason: str = Field(max_length=500)
