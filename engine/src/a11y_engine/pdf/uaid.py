"""The PDF/UA identifier (pdfuaid:part in XMP).

It is a claim that the file follows PDF/UA-1, so the engine only adds it after veraPDF has
found no machine-checkable failure apart from the missing identifier itself, and checks
the file again afterwards. It is never a claim of legal compliance: many PDF/UA and WCAG
requirements need a person to judge them, which is what the review step is for.
"""

from __future__ import annotations

import warnings
from pathlib import Path

import pikepdf

from a11y_engine.pdf.xmp import tidy_xmp

IDENTIFIER_RULE = "5-1"


def add_pdfua_identifier(src: Path, dst: Path) -> None:
    warnings.filterwarnings("ignore", message="The metadata field", category=UserWarning)
    with pikepdf.open(src) as pdf:
        tidy_xmp(pdf)
        with pdf.open_metadata(set_pikepdf_as_editor=False) as meta:
            meta["pdfuaid:part"] = "1"
        pdf.save(dst)
