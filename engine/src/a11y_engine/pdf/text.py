"""Plain text helpers built on pypdf (BSD). Text is data: it is only measured, never executed."""

from __future__ import annotations

import logging
from pathlib import Path

from pypdf import PdfReader

log = logging.getLogger(__name__)
logging.getLogger("pypdf").setLevel(logging.ERROR)  # font parsing notes are noise here


def extract_text(path: Path, max_pages: int = 3, max_chars: int = 20000) -> list[str]:
    """Return the text of the first pages, one string per page. Empty strings on failure."""
    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            reader.decrypt("")
        out: list[str] = []
        for page in reader.pages[:max_pages]:
            try:
                out.append((page.extract_text() or "")[:max_chars])
            except Exception:  # damaged content stream: skip the page
                out.append("")
        return out
    except Exception as exc:
        log.info("text extraction failed: %s", type(exc).__name__)
        return []
