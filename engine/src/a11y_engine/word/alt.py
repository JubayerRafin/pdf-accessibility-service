"""Picture descriptions for Word files from the same Claude step as for PDFs (ADR 14): one call
per distinct picture, the same caps per file and per day, and every draft goes to review."""

from __future__ import annotations

import io

from PIL import Image, UnidentifiedImageError

from a11y_engine.llm.client import JudgmentClient
from a11y_engine.structure.judgment import JudgmentReport, _Drafter, _is_decorative, _texts
from a11y_engine.word.fix import AltDrafter

MIN_SIDE_PX = 16  # spacers and dots are not sent
MAX_PIXELS = 40_000_000


def to_png(data: bytes) -> bytes | None:
    """The picture as PNG, or None for a format Pillow can't read here (EMF, WMF, SVG)."""
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        with Image.open(io.BytesIO(data)) as im:
            if min(im.size) < MIN_SIDE_PX:
                return None
            im.thumbnail((1568, 1568))
            out = io.BytesIO()
            im.convert("RGBA" if im.mode in ("RGBA", "LA", "P") else "RGB").save(out, "PNG")
            return out.getvalue()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        return None


def make_drafter(client: JudgmentClient, report: JudgmentReport) -> AltDrafter:
    drafter = _Drafter(client, report)

    def draft(data: bytes, context: str) -> tuple[str, bool, bool] | None:
        png = to_png(data)
        if png is None:
            report.not_drafted += 1
            return None
        ans = drafter.draft("word picture", png, "A picture in a Word document.\n" + context)
        if ans is None:
            report.not_drafted += 1
            return None
        if _is_decorative(ans):
            report.marked_decorative += 1
            return "", True, False
        alt, _long = _texts(ans)
        if not alt:
            report.not_drafted += 1
            return None
        report.alt_drafted += 1
        return alt, False, ans.confidence == "low"

    return draft
