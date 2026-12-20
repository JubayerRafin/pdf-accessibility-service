"""Judgment steps that need Claude: alt text drafts and the "screen reader replay" check.

Both answers are drafts. Alt text always stays marked for the reviewer, and the reading
order check only routes pages to careful review; it never reorders anything by itself.
Only the cropped picture or page image and short text snippets are sent, never the file.

Alt text follows the W3C images tutorial (decorative, informative, images of text, complex
images) and WCAG techniques PDF1 and PDF4; see docs/decisions/0012-alt-text-drafts.md.
Every call is priced first and checked against the caps; when a cap is reached, or the API
fails, the remaining pictures keep their placeholder and the reviewer writes the text.
"""

from __future__ import annotations

import hashlib
import io
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from a11y_engine.llm.client import (
    MAX_IMAGE_SIDE,
    JudgmentClient,
    JudgmentError,
    JudgmentOverBudget,
    JudgmentUnavailable,
    png_size,
)
from a11y_engine.llm.schemas import COMPLEX_KINDS, AltTextDraft, ReadingOrderCheck
from a11y_engine.structure.plan import Block, PagePlan, StructurePlan
from a11y_engine.structure.verify import crop_png, render_png

if TYPE_CHECKING:
    from a11y_engine.structure.retag import RepairPlan

log = logging.getLogger(__name__)

ALT_INSTRUCTIONS = """\
You write alternative text for one picture in a PDF, for people who use screen readers. The
picture is attached. The document text around it is given for context: use it to work out why
the picture is there, because the same picture needs different words in different places.

Decide first what kind of picture it is (image_type), then:
- Decorative: borders, dividers, background textures, ornaments, spacers, and pictures that
  only repeat text right next to them. Set decorative to true and leave alt_text,
  long_description and text_in_image empty. When unsure, the picture is not decorative.
- Photo or illustration: say what matters for the document's point (the action, the setting,
  the object), not every visual detail. Name a person only if the caption or nearby text
  names them; never guess anyone's identity, age, gender, race or feelings.
- Logo: the organisation's name and the word logo, for example "City of Springfield logo".
- Icon: what it means here ("Warning", "Phone"), not what it looks like.
- Picture of text (text_image), including scanned paragraphs and banners: alt_text is that
  text, word for word. If it is longer than 250 characters, put the full text in
  long_description and a short summary in alt_text.
- Chart: alt_text gives the chart type, the subject and the main finding in one sentence.
  long_description gives the axes and units, each series with its key values, and the
  trend, highest and lowest points. Write only numbers you can read; if a value is unclear,
  say so in reviewer_note instead of guessing.
- Diagram or flowchart: alt_text says what it shows; long_description gives the parts and
  steps in order and how they connect.
- Map: alt_text names the area; long_description says what is marked and where.
- Picture of a table (table_image): alt_text says what the table holds; long_description
  reads it row by row as "header: value".
- Screenshot: the screen shown and the part that matters for the text around it.
- Signature: "Signature of" and the printed name next to it, if there is one.

Rules for alt_text: at most 250 characters, one or two plain sentences, the most important
point first. Do not start with "Image of", "Picture of" or "Graphic of". Do not copy the
caption or the nearby text; if the caption already says what the picture shows, say only what
it adds. Leave long_description empty for photos, logos, icons and other simple pictures.
Copy visible words into text_in_image exactly as written. Write in the language of the
document text. Set confidence to low when the picture is blurred, cut off or its purpose is
unclear, and say in reviewer_note what a person should check."""

ORDER_INSTRUCTIONS = (
    "You check the reading order of one PDF page. The picture shows the page. The document "
    "lists the page's blocks in the order a screen reader will read them, each with an id. "
    "Compare that order with the order a sighted reader would follow on the page (columns "
    "top to bottom, left column first, captions next to their figure). Set order_ok to false "
    "if any block is read out of place, and list the ids of the blocks that are out of place "
    "in problem_block_ids. Keep the reason short."
)


MAX_ALT = 400
MAX_LONG = 1500
CONTEXT_CHARS = 600  # of text before and after a picture


@dataclass
class JudgmentReport:
    alt_drafted: int = 0
    long_descriptions: int = 0
    marked_decorative: int = 0
    reused: int = 0  # the same picture again (a logo on every page): one call, one answer
    not_drafted: int = 0  # left with a placeholder: over a cap, too small, an error
    pages_checked: int = 0
    pages_flagged: list[int] = field(default_factory=list)
    stopped: str = ""  # why calls stopped early: "file cap", "day cap", "API unavailable"
    errors: list[str] = field(default_factory=list)
    calls: list[dict[str, Any]] = field(default_factory=list)
    budget: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "alt_drafted": self.alt_drafted,
            "long_descriptions": self.long_descriptions,
            "marked_decorative": self.marked_decorative,
            "reused": self.reused,
            "not_drafted": self.not_drafted,
            "pages_checked": self.pages_checked,
            "pages_flagged": self.pages_flagged,
            "stopped": self.stopped,
            "errors": self.errors,
            "cost_usd": round(sum(c.get("cost_usd", 0.0) for c in self.calls), 6),
            "calls": len(self.calls),
            "budget": self.budget,
        }

    def summary(self) -> str:
        out = (
            f"{self.alt_drafted} alt text draft(s) ({self.long_descriptions} with a long "
            f"description), {self.marked_decorative} decorative"
        )
        if self.not_drafted:
            out += f", {self.not_drafted} left for the reviewer"
        if self.stopped:
            out += f" (stopped: {self.stopped})"
        return out


def _clip(text: str, limit: int) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("; "))
    return (cut[: end + 1] if end > limit // 2 else cut.rstrip() + "…").strip()


def _fit(image: bytes) -> bytes:
    """Scale a crop down to what the API would use anyway, so less is uploaded."""
    w, h = png_size(image)
    if max(w, h) <= MAX_IMAGE_SIDE:
        return image
    from PIL import Image

    scale = MAX_IMAGE_SIDE / max(w, h)
    with Image.open(io.BytesIO(image)) as im:
        small = im.resize((max(1, int(w * scale)), max(1, int(h * scale))))
        buf = io.BytesIO()
        small.save(buf, "PNG")
    return buf.getvalue()


def _doc_title(plan: StructurePlan) -> str:
    if plan.title:
        return plan.title
    for b in plan.blocks():
        if b.role == "heading" and b.text:
            return b.text[:200]
    return ""


def _context(plan: StructurePlan, pp: PagePlan, fig: Block) -> str:
    """What a sighted reader sees around the picture: title, section, caption, text."""
    by_id = {b.id: b for b in pp.blocks}
    order = [by_id[i] for i in pp.order if i in by_id]
    if fig not in order:  # not in the reading order: use the blocks nearest to it
        order = sorted(
            (b for b in pp.blocks if b.role != "artifact"),
            key=lambda b: -(b.bbox[1] + b.bbox[3]),
        )
        order.append(fig)
        order.sort(key=lambda b: -(b.bbox[1] + b.bbox[3]))
    pos = order.index(fig)
    section = ""
    for page in plan.pages:  # the last heading before the picture in reading order
        blocks = {b.id: b for b in page.blocks}
        ids = page.order if page is not pp else [b.id for b in order[:pos]]
        for bid in ids:
            b = blocks.get(bid)
            if b is not None and b.role == "heading" and b.text:
                section = b.text
        if page is pp:
            break

    def text_of(blocks: list[Block]) -> str:
        return " ".join(b.text for b in blocks if b.role != "figure" and b.text)

    before = text_of(order[:pos])[-CONTEXT_CHARS:]
    after = text_of(order[pos + 1 :])[:CONTEXT_CHARS]
    share = 100 * max(fig.bbox[2] - fig.bbox[0], 0) * max(fig.bbox[3] - fig.bbox[1], 0)
    share /= max(pp.width * pp.height, 1.0)
    lines = [
        f"Document title: {_doc_title(plan) or '(none)'}",
        f"Section heading: {section[:200] or '(none)'}",
        f"Caption: {fig.caption or '(none)'}",
        f"Text before the picture: {before or '(none)'}",
        f"Text after the picture: {after or '(none)'}",
        f"Picture size: about {round(share)}% of the page",
    ]
    if "figure_has_text" in fig.flags:
        lines.append("The picture holds words that a screen reader would otherwise skip.")
    return "\n".join(lines)


class _Drafter:
    """Sends pictures one by one, reuses answers for repeated pictures, stops at a cap."""

    def __init__(self, client: JudgmentClient, report: JudgmentReport) -> None:
        self.client = client
        self.report = report
        self.seen: dict[str, AltTextDraft | None] = {}

    def draft(self, label: str, image: bytes, text: str) -> AltTextDraft | None:
        key = hashlib.sha256(image).hexdigest()
        if key in self.seen:
            ans = self.seen[key]
            if ans is not None:
                self.report.reused += 1
            return ans
        if self.report.stopped:
            return None
        try:
            ans = self.client.judge(
                "alt_text", ALT_INSTRUCTIONS, text, AltTextDraft, 1, [_fit(image)]
            )
        except JudgmentOverBudget as exc:
            self.report.stopped = f"{exc.scope} cap"
            return None
        except JudgmentUnavailable:
            self.report.stopped = "API unavailable"
            self.report.errors.append(f"{label}: API unavailable")
            return None
        except (JudgmentError, OSError, ValueError) as exc:
            self.report.errors.append(f"{label}: {type(exc).__name__}")
            return None
        self.seen[key] = ans
        return ans


def _texts(ans: AltTextDraft) -> tuple[str, str]:
    """Short alt and long description from an answer (both empty if it has neither)."""
    alt = ans.alt_text.strip()
    words = ans.text_in_image.strip()
    if not alt and ans.image_type == "text_image" and words:
        alt = words
    long = ans.long_description.strip()
    if ans.image_type not in COMPLEX_KINDS and ans.image_type != "text_image":
        long = ""
    return _clip(alt, MAX_ALT), _clip(long, MAX_LONG)


def _is_decorative(ans: AltTextDraft) -> bool:
    return ans.decorative or ans.image_type == "decorative"


def _apply(b: Block, ans: AltTextDraft, report: JudgmentReport) -> None:
    b.needs_review = True
    b.alt_kind = ans.image_type
    b.alt_note = _clip(ans.reviewer_note, 300)
    if _is_decorative(ans):
        if "decorative" not in b.flags:
            b.flags.append("decorative")
        b.alt, b.alt_long, b.alt_source = "", "", "claude"
        report.marked_decorative += 1
        return
    alt, long = _texts(ans)
    if not alt:
        report.errors.append(f"{b.id}: empty answer")
        report.not_drafted += 1
        return
    b.alt, b.alt_long, b.alt_source = alt, long, "claude"
    if ans.confidence == "low":
        b.flags.append("alt_low_confidence")
    report.alt_drafted += 1
    report.long_descriptions += bool(long)


def draft_alt_text(
    client: JudgmentClient,
    plan: StructurePlan,
    pdf: Path,
    max_figures: int,
    report: JudgmentReport,
    min_pt: float = 6.0,
) -> None:
    drafter = _Drafter(client, report)
    n = 0
    for pp in plan.pages:
        for b in pp.blocks:
            if b.role != "figure" or b.alt_source not in ("", "placeholder"):
                continue
            if "decorative" in b.flags:
                continue
            w, h = b.bbox[2] - b.bbox[0], b.bbox[3] - b.bbox[1]
            if w < min_pt or h < min_pt:
                b.flags.append("alt_not_drafted_small")
                report.not_drafted += 1
                continue
            if n >= max_figures:
                b.flags.append("alt_not_drafted_limit")
                report.not_drafted += 1
                continue
            try:
                image = crop_png(pdf, pp.index, b.bbox, pp.height)
            except (OSError, ValueError) as exc:
                report.errors.append(f"{b.id}: {type(exc).__name__}")
                report.not_drafted += 1
                continue
            calls = len(client.calls)
            ans = drafter.draft(b.id, image, _context(plan, pp, b))
            n += len(client.calls) > calls
            if ans is None:
                if report.stopped:
                    b.flags.append("alt_not_drafted_budget")
                report.not_drafted += 1
                continue
            _apply(b, ans, report)


def check_reading_order(
    client: JudgmentClient, plan: StructurePlan, pdf: Path, below: float, report: JudgmentReport
) -> None:
    for pp in plan.pages:
        if report.stopped:
            return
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
        except JudgmentOverBudget as exc:
            report.stopped = f"{exc.scope} cap"
            return
        except JudgmentUnavailable:
            report.stopped = "API unavailable"
            return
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
    min_pt: float = 6.0,
) -> JudgmentReport:
    report = JudgmentReport()
    draft_alt_text(client, plan, pdf, max_figures, report, min_pt)
    check_reading_order(client, plan, pdf, order_below, report)
    report.calls = [c.__dict__ for c in client.calls]
    report.budget = client.budget.as_dict()
    return report


# ---------------------------------------------------------------- tagged files (repair)


def _repair_context(pdf: Path, page: int, bbox: tuple[float, float, float, float]) -> str:
    """Title and the page text just above and below a picture in an already tagged file."""
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(pdf))
    try:
        title = str(doc.get_metadata_dict().get("Title", "") or "")[:200]
        pg = doc[page]
        tp = pg.get_textpage()
        x0, y0, x1, y1 = bbox
        above = tp.get_text_bounded(top=min(y1 + 160, pg.get_height()), bottom=y1)
        below = tp.get_text_bounded(top=y0, bottom=max(y0 - 160, 0))
        inside = tp.get_text_bounded(left=x0, bottom=y0, right=x1, top=y1)
        tp.close()
        pg.close()
    finally:
        doc.close()

    def tidy(t: str) -> str:
        return " ".join(t.split())

    lines = [
        f"Document title: {title or '(none)'}",
        f"Text above the picture: {tidy(above)[-CONTEXT_CHARS:] or '(none)'}",
        f"Text below the picture: {tidy(below)[:CONTEXT_CHARS] or '(none)'}",
    ]
    if tidy(inside):
        lines.append(f"Text drawn over the picture: {tidy(inside)[:300]}")
    return "\n".join(lines)


def draft_repair_alts(
    client: JudgmentClient,
    rp: RepairPlan,
    pdf: Path,
    max_figures: int,
    min_pt: float = 6.0,
) -> JudgmentReport:
    """Drafts for pictures in a tagged file that have no description. The drafts go into
    rp.drafted_alts; the caller runs the repair again so they reach the file."""
    import pypdfium2 as pdfium

    report = JudgmentReport()
    drafter = _Drafter(client, report)
    heights: dict[int, float] = {}
    n = 0
    for item in rp.items:
        if item.kind not in ("figure_alt", "new_figure") or item.alt_source != "placeholder":
            continue
        if item.id in rp.reviewed_alts or item.id in rp.drafted_alts:
            continue
        if item.page is None or item.bbox is None:
            report.not_drafted += 1
            continue
        x0, y0, x1, y1 = item.bbox
        if x1 - x0 < min_pt or y1 - y0 < min_pt:
            report.not_drafted += 1
            continue
        if n >= max_figures:
            report.not_drafted += 1
            continue
        try:
            if item.page not in heights:
                doc = pdfium.PdfDocument(str(pdf))
                try:
                    heights[item.page] = float(doc[item.page].get_height())
                finally:
                    doc.close()
            image = crop_png(pdf, item.page, item.bbox, heights[item.page])
            text = _repair_context(pdf, item.page, item.bbox)
        except (OSError, ValueError, IndexError, pdfium.PdfiumError) as exc:
            report.errors.append(f"{item.id}: {type(exc).__name__}")
            report.not_drafted += 1
            continue
        calls = len(client.calls)
        ans = drafter.draft(item.id, image, text)
        n += len(client.calls) > calls
        if ans is None:
            report.not_drafted += 1
            continue
        note = _clip(ans.reviewer_note, 300)
        if _is_decorative(ans):
            # An existing Figure tag is the author's; the reviewer decides whether it goes.
            rp.drafted_notes[item.id] = "an AI draft thinks this is decoration only" + (
                f"; {note}" if note else ""
            )
            report.marked_decorative += 1
            continue
        alt, long = _texts(ans)
        if not alt:
            report.not_drafted += 1
            continue
        rp.drafted_alts[item.id] = " ".join(t for t in (alt, long) if t)
        if note:
            rp.drafted_notes[item.id] = note
        report.alt_drafted += 1
        report.long_descriptions += bool(long)
    report.calls = [c.__dict__ for c in client.calls]
    report.budget = client.budget.as_dict()
    return report
