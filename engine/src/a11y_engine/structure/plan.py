"""The structure plan: what the engine thinks each piece of a page is, and in which order.

The plan is the one source of truth between analysis, the Claude judgment steps, the
reviewer and the tag writer. The writer applies a plan to the untouched original, so a
reviewer's edit is just a changed plan followed by a fresh write. Which operators belong
to which block is fixed by analysis. The reviewer can split a block between two lines, or
join it again, but every operator stays in exactly one block, so an edit can never move or
drop page content.

A plan holds short text snippets from the document. It is stored with the job report and
follows the same deletion rules; it never goes into the job database or the logs.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Role = Literal["heading", "paragraph", "list_item", "caption", "figure", "table", "artifact"]
HeaderKind = Literal["", "column", "row"]
ArtifactKind = Literal[
    "header", "footer", "page_number", "decorative", "background", "layout", "empty"
]
AltSource = Literal["", "claude", "reviewer", "placeholder", "author"]

PLACEHOLDER_ALT = "Description needed"
TABLE_FLAG_TEXT = {
    "table_header_guess": "which rows and columns are headers",
    "table_no_headers": "no header cells found",
    "table_text_across_cells": "some text runs across cells",
    "table_empty_cells": "many empty cells",
    "table_low_confidence": "the grid is uncertain",
    "table_continued": "it continues from the previous page",
    "table_pictures": "it holds pictures that need descriptions",
}
PLAN_VERSION = 1


def full_alt(b: Block) -> str:
    """The text written to the Figure's /Alt: the short text, then any long description.

    PDF has no separate long-description field that screen readers announce, so a chart's
    description follows its short alt text in the same entry (ADR 14).
    """
    return " ".join(t.strip() for t in (b.alt, b.alt_long) if t.strip())


def _area(bbox: tuple[float, float, float, float]) -> float:
    return max(bbox[2] - bbox[0], 0.0) * max(bbox[3] - bbox[1], 0.0)


class TableCell(BaseModel):
    row: int = Field(ge=0)
    col: int = Field(ge=0)
    rowspan: int = Field(default=1, ge=1)
    colspan: int = Field(default=1, ge=1)
    header: HeaderKind = ""  # TH with Scope Column or Row; "" is a TD
    bbox: tuple[float, float, float, float]
    text: str = ""  # snippet for the reviewer (max 120 chars)
    ops: list[int] = Field(default_factory=list)  # text operators drawn in this cell
    figure_ops: list[int] = Field(default_factory=list)  # pictures drawn in this cell


class TableSpec(BaseModel):
    """A table's grid. Cells cover every (row, col) exactly once, spans included."""

    rows: int = Field(ge=1)
    cols: int = Field(ge=1)
    header_rows: int = Field(default=0, ge=0)  # leading rows of column headers
    row_headers: bool = False  # the first column holds row headers
    header_source: str = ""  # which signal decided the headers (for the reviewer and eval)
    cells: list[TableCell] = Field(default_factory=list)
    continues: str | None = None  # id of the table on an earlier page that this one continues
    repeated_header_ops: list[int] = Field(default_factory=list)  # repeated header row, not read
    detector: str = ""
    score: float = 0.0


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
    alt_long: str = ""  # long description of a chart, diagram or map; read after alt
    alt_kind: str = ""  # picture kind from the AI draft (photo, chart, logo, ...)
    alt_note: str = ""  # what the AI draft says the reviewer should check
    caption: str = ""  # nearby caption text, context for alt text
    flags: list[str] = Field(default_factory=list)
    needs_review: bool = False
    confirmed: bool = False  # a person looked at it in the review console
    table: TableSpec | None = None  # for role "table"
    split_from: str = ""  # the reviewer split this off the start of that block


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
    confirmed: bool = False  # a person checked the page's own notes (scans: OCR text, pictures)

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
            if "ocr_uncertain" in p.flags and not p.confirmed:
                items.append(
                    f"page {p.index + 1}: the text read from the scan is uncertain; "
                    "compare it with the page image"
                )
            if "scan_picture" in p.flags and not p.confirmed:
                items.append(
                    f"page {p.index + 1}: the scan seems to hold a picture or chart; it is part "
                    "of the scanned image, so say what it shows in the text around it"
                )
            if "scanner_text_layer" in p.flags and not p.confirmed:
                items.append(
                    f"page {p.index + 1}: its text comes from the scanner's own OCR "
                    "and was not checked"
                )
            order_only = 0  # blocks flagged only because the page's reading order is unclear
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
                decorative = b.role == "figure" and "decorative" in b.flags
                if decorative and b.alt_source == "claude" and not b.confirmed:
                    items.append(
                        f"{where} was marked as decoration by an AI draft; "
                        "check that it adds no information"
                    )
                elif b.role == "figure" and (
                    b.alt_source == "placeholder" or (not decorative and not full_alt(b))
                ):
                    items.append(f"{where} has no description")
                elif b.role == "figure" and b.alt_source == "claude" and not b.confirmed:
                    note = f" ({b.alt_note})" if b.alt_note else ""
                    items.append(f"{where} has an AI-drafted description to check{note}")
                elif "ocr_low_confidence" in b.flags and b.needs_review and not b.confirmed:
                    items.append(
                        f"page {p.index + 1}: {b.id} ({b.role}) was read from the scan with "
                        "low confidence; check its text"
                    )
                elif b.role == "table" and b.needs_review and not b.confirmed:
                    why = ", ".join(TABLE_FLAG_TEXT[f] for f in b.flags if f in TABLE_FLAG_TEXT)
                    items.append(
                        f"page {p.index + 1}: table {b.id} needs a check ({why or 'grid'})"
                    )
                elif "no_headings" in b.flags and b.needs_review and not b.confirmed:
                    items.append(
                        f"page {p.index + 1}: no headings were found; check whether "
                        f"“{b.text[:60]}” is the title and mark the headings"
                    )
                elif "caps_heading" in b.flags and b.needs_review and not b.confirmed:
                    items.append(
                        f"page {p.index + 1}: “{b.text[:60]}” was made a heading because it "
                        "is centred in capitals; check it"
                    )
                elif (
                    b.needs_review
                    and not b.confirmed
                    and not (
                        b.role == "figure" and {"large_figure", "figure_has_text"} & set(b.flags)
                    )
                ):
                    if "order_unclear" in b.flags:
                        order_only += 1
                    else:
                        items.append(f"page {p.index + 1}: {b.id} ({b.role}) needs a check")
            if order_only:
                items.append(
                    f"page {p.index + 1}: the reading order is not certain; check the order of "
                    f"its {order_only} block(s)"
                )
        return items
