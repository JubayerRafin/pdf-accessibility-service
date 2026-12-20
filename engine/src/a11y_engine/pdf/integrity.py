"""Checks that a fix did not change what the page shows or says.

Settings fixes must not touch page content. We compare a hash of each page's
content streams and the extracted text before and after. Later stages that add
tags will add a rendered visual diff on top of this.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pikepdf

from a11y_engine.pdf.text import extract_text


def page_content_hashes(path: Path) -> list[str]:
    out: list[str] = []
    with pikepdf.open(path) as pdf:
        for page in pdf.pages:
            h = hashlib.sha256()
            contents = page.obj.get("/Contents")
            if isinstance(contents, pikepdf.Array):
                for s in contents:
                    h.update(s.read_bytes())
            elif contents is not None:
                h.update(contents.read_bytes())
            out.append(h.hexdigest())
    return out


def compare(before: Path, after: Path, text_pages: int = 50) -> dict[str, object]:
    hb, ha = page_content_hashes(before), page_content_hashes(after)
    changed = [i + 1 for i, (a, b) in enumerate(zip(hb, ha, strict=False)) if a != b]
    tb = extract_text(before, max_pages=text_pages)
    ta = extract_text(after, max_pages=text_pages)
    return {
        "pages_before": len(hb),
        "pages_after": len(ha),
        "pages_with_changed_content": changed,
        "text_identical": tb == ta,
        "ok": len(hb) == len(ha) and not changed and tb == ta,
    }
