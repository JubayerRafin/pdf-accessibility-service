"""Judgment steps that need Claude: alt text drafts and the "screen reader replay" check.

Both answers are drafts. Alt text always stays marked for the reviewer, and the reading
order check only routes pages to careful review; it never reorders anything by itself.
Only the cropped picture or page image and short text snippets are sent, never the file.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from a11y_engine.llm.client import JudgmentClient, JudgmentError
from a11y_engine.llm.schemas import AltTextDraft, ReadingOrderCheck
from a11y_engine.structure.plan import PagePlan, StructurePlan
from a11y_engine.structure.verify import crop_png, render_png

log = logging.getLogger(__name__)

ALT_INSTRUCTIONS = (
    "You write alternative text for a picture in a PDF document, for people who use screen "
    "readers. Describe what the picture shows and why it is there in one or two plain "
    "sentences, at most 250 characters. Give the key numbers or trend of a chart. Do not "
    "start with 'Image of' or 'Picture of'. If the caption already says everything the picture "
    "shows, say what the caption leaves out. Set decorative to true only for a picture that "
    "adds no information, such as a border, divider or background texture, and then leave "
    "alt_text empty. The document text around the picture is given for context."
)

ORDER_INSTRUCTIONS = (
    "You check the reading order of one PDF page. The picture shows the page. The document "
    "lists the page's blocks in the order a screen reader will read them, each with an id. "
    "Compare that order with the order a sighted reader would follow on the page (columns "
    "top to bottom, left column first, captions next to their figure). Set order_ok to false "
    "if any block is read out of place, and list the ids of the blocks that are out of place "
    "in problem_block_ids. Keep the reason short."
)


@dataclass
class JudgmentReport:
    alt_drafted: int = 0
    marked_decorative: int = 0
    pages_checked: int = 0
    pages_flagged: list[int] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    calls: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "alt_drafted": self.alt_drafted,
            "marked_decorative": self.marked_decorative,
            "pages_checked": self.pages_checked,
            "pages_flagged": self.pages_flagged,
            "errors": self.errors,
            "cost_usd": round(sum(c.get("cost_usd", 0.0) for c in self.calls), 6),
            "calls": len(self.calls),
        }


def _context(pp: PagePlan, bbox: tuple[float, float, float, float]) -> str:
    """Text of the blocks just above and below a figure, plus its caption."""
    near = sorted(
        (b for b in pp.blocks if b.role not in ("figure", "artifact") and b.text),
        key=lambda b: min(abs(b.bbox[1] - bbox[3]), abs(bbox[1] - b.bbox[3])),
    )
    return "\n".join(b.text[:300] for b in near[:3])


def draft_alt_text(
    client: JudgmentClient, plan: StructurePlan, pdf: Path, max_figures: int, report: JudgmentReport
) -> None:
    n = 0
    for pp in plan.pages:
        for b in pp.blocks:
            if b.role != "figure" or b.alt_source not in ("", "placeholder"):
                continue
            if n >= max_figures:
                b.flags.append("alt_not_drafted_limit")
                continue
            n += 1
            try:
                image = crop_png(pdf, pp.index, b.bbox, pp.height)
                text = f"Caption: {b.caption or '(none)'}\nNearby text:\n{_context(pp, b.bbox)}"
                ans = client.judge("alt_text", ALT_INSTRUCTIONS, text, AltTextDraft, 1, [image])
            except (JudgmentError, OSError, ValueError) as exc:
                report.errors.append(f"{b.id}: {type(exc).__name__}")
                continue
            b.needs_review = True
            if ans.decorative:
                b.flags.append("decorative")
                b.alt = ""
                b.alt_source = "claude"
                report.marked_decorative += 1
            elif ans.alt_text.strip():
                b.alt = ans.alt_text.strip()
                b.alt_source = "claude"
                if ans.confidence == "low":
                    b.flags.append("alt_low_confidence")
                report.alt_drafted += 1


def check_reading_order(
    client: JudgmentClient, plan: StructurePlan, pdf: Path, below: float, report: JudgmentReport
) -> None:
    for pp in plan.pages:
        if not pp.supported or len(pp.order) < 3:
            continue
        if pp.order_agreement is not None and pp.order_agreement >= below:
            continue
        by_id = {b.id: b for b in pp.blocks}
        listing = "\n".join(
            f"[{bid}] {by_id[bid].role}: {(by_id[bid].text or '(picture)')[:160]}"
            for bid in pp.order
        )
        try:
            image = render_png(pdf, pp.index, scale=1.0)
            ans = client.judge(
                "reading_order", ORDER_INSTRUCTIONS, listing, ReadingOrderCheck, 1, [image]
            )
        except (JudgmentError, OSError, ValueError) as exc:
            report.errors.append(f"page {pp.index + 1}: {type(exc).__name__}")
            continue
        report.pages_checked += 1
        if not ans.order_ok:
            report.pages_flagged.append(pp.index + 1)
            if "order_check_failed" not in pp.flags:
                pp.flags.append("order_check_failed")
            for bid in ans.problem_block_ids:
                blk = by_id.get(bid)
                if blk is not None:
                    blk.needs_review = True
                    blk.flags.append("order_flagged")


def run_judgment(
    client: JudgmentClient,
    plan: StructurePlan,
    pdf: Path,
    max_figures: int = 40,
    order_below: float = 0.9,
) -> JudgmentReport:
    report = JudgmentReport()
    draft_alt_text(client, plan, pdf, max_figures, report)
    check_reading_order(client, plan, pdf, order_below, report)
    report.calls = [c.__dict__ for c in client.calls]
    return report
