"""JSON schemas for the judgment steps. Answers are drafts; a person checks every one.

Every field is required (structured outputs need that). Length limits are given to the
model in the descriptions and checked again here; they are left out of the schema sent to
the API, see client._strict.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ImageKind = Literal[
    "photo",
    "illustration",
    "logo",
    "icon",
    "chart",
    "diagram",
    "map",
    "table_image",
    "text_image",
    "screenshot",
    "signature",
    "decorative",
    "other",
]

# Kinds whose information does not fit a short alt text (W3C WAI "complex images").
COMPLEX_KINDS = frozenset({"chart", "diagram", "map", "table_image"})


class AltTextDraft(BaseModel):
    image_type: ImageKind = Field(description="What kind of picture this is")
    decorative: bool = Field(
        description="True only if the picture adds no information and can be skipped"
    )
    alt_text: str = Field(
        max_length=400,
        description="Short alternative text, at most 250 characters. Empty when decorative",
    )
    long_description: str = Field(
        max_length=2000,
        description=(
            "Only for charts, diagrams, maps and pictures of tables: the information they "
            "carry (values, trends, steps, relationships), at most 1200 characters. "
            "Empty for every other picture"
        ),
    )
    text_in_image: str = Field(
        max_length=1000,
        description="Words visible in the picture, copied exactly; empty if none",
    )
    confidence: Literal["low", "medium", "high"]
    reviewer_note: str = Field(
        max_length=300,
        description=(
            "What the reviewer should check, such as numbers that were hard to read or a "
            "purpose the context did not make clear; empty if nothing"
        ),
    )


class ReadingOrderCheck(BaseModel):
    order_ok: bool
    problem_block_ids: list[str] = Field(default_factory=list)
    reason: str = Field(max_length=500)
