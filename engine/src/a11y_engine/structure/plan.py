"""The structure plan: what the engine thinks each piece of a page is, and in which order.

The plan is the one source of truth between analysis, the Claude judgment steps, the
reviewer and the tag writer. The writer applies a plan to the untouched original, so a
reviewer's edit is just a changed plan followed by a fresh write. Which operators belong
to which block is fixed by analysis and cannot be edited, so an edit can never move or
drop page content.

A plan holds short text snippets from the document. It is stored with the job report and
follows the same deletion rules; it never goes into the job database or the logs.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Role = Literal["heading", "paragraph", "list_item", "caption", "figure", "artifact"]
ArtifactKind = Literal[
    "header", "footer", "page_number", "decorative", "background", "layout", "empty"
]
AltSource = Literal["", "claude", "reviewer", "placeholder", "author"]

PLACEHOLDER_ALT = "Description needed"
PLAN_VERSION = 1


def _area(bbox: tuple[float, float, float, float]) -> float:
    return max(bbox[2] - bbox[0], 0.0) * max(bbox[3] - bbox[1], 0.0)


class Block(BaseModel):
    id: str
    role: Role
    level: int | None = Field(default=None, ge=1, le=6)
    bbox: tuple[float, float, float, float]
    text: str = ""  # snippet for the reviewer (max 300 chars); empty for figures
    ops: list[int] = Field(default_factory=list)  # counted operator indices on the page
    label_ops: list[int] = Field(default_factory=list)  # list label ("•", "1.") operators
    font_size: float = 0.0
    bold: bool = False
    artifact_kind: ArtifactKind | None = None
    alt: str = ""
    alt_source: AltSource = ""
    caption: str = ""  # nearby caption text, context for alt text
    flags: list[str] = Field(default_factory=list)
    needs_review: bool = False
    confirmed: bool = False  # a person looked at it in the review console


class PagePlan(BaseModel):
    index: int
    width: float
    height: float
    rotate: int = 0
    origin: tuple[float, float] = (0.0, 0.0)
    supported: bool = True
    reason: str = ""
    blocks: list[Block] = Field(default_factory=list)
    order: list[str] = Field(default_factory=list)  # tagged block ids in reading order
    order_agreement: float | None = None  # Kendall tau: layout order vs content order
    flags: list[str] = Field(default_factory=list)

    def block(self, block_id: str) -> Block | None:
        return next((b for b in self.blocks if b.id == block_id), None)


class StructurePlan(BaseModel):
    version: int = PLAN_VERSION
    supported: bool = True
    reason: str = ""
    title: str = ""  # set by the reviewer; otherwise the settings step decides
    lang: str = ""  # BCP 47 tag set by the reviewer
    body_font_size: float = 0.0
    pages: list[PagePlan] = Field(default_factory=list)
    flags: list[str] = Field(default_factory=list)

    def blocks(self) -> list[Block]:
        return [b for p in self.pages for b in p.blocks]

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for b in self.blocks():
            key = f"h{b.level}" if b.role == "heading" else b.role
            out[key] = out.get(key, 0) + 1
        return out

    def open_items(self) -> list[str]:
        """What still blocks approval: placeholder alt text and unconfirmed review items."""
        items: list[str] = []
        for p in self.pages:
            for b in p.blocks:
                where = f"page {p.index + 1}: picture {b.id}"
                if b.role == "figure" and not b.confirmed:
                    # Text inside a figure is not read aloud, so these come first.
                    if "large_figure" in b.flags:
                        share = round(100 * _area(b.bbox) / max(p.width * p.height, 1.0))
                        items.append(
                            f"{where} covers {share}% of the page; "
                            "check no body text is hidden in it"
                        )
                    if "figure_has_text" in b.flags:
                        items.append(
                            f"{where} holds text that a screen reader will skip; "
                            "keep it only if the text is part of the picture"
                        )
                if b.role == "figure" and (b.alt_source == "placeholder" or not b.alt.strip()):
                    items.append(f"{where} has no description")
                elif (
                    b.needs_review
                    and not b.confirmed
                    and not (
                        b.role == "figure" and {"large_figure", "figure_has_text"} & set(b.flags)
                    )
                ):
                    items.append(f"page {p.index + 1}: {b.id} ({b.role}) needs a check")
        return items
