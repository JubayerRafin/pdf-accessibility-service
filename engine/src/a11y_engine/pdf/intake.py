"""Intake: decide whether a file can enter the pipeline at all."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pikepdf


class IntakeError(Exception):
    """The file can't be processed. `code` is stable and safe to show to users."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class IntakeInfo:
    pages: int
    pdf_version: str
    encrypted: bool
    tagged: bool
    has_struct_tree: bool
    has_forms: bool
    producer: str


def inspect(path: Path, max_pages: int, max_bytes: int) -> IntakeInfo:
    size = path.stat().st_size
    if size == 0:
        raise IntakeError("empty", "The file is empty.")
    if size > max_bytes:
        raise IntakeError("too_large", f"The file is larger than {max_bytes // (1024 * 1024)} MB.")
    with path.open("rb") as fh:
        head = fh.read(1024)
    if b"%PDF-" not in head:
        raise IntakeError("not_pdf", "The file is not a PDF.")
    try:
        pdf = pikepdf.open(path)
    except pikepdf.PasswordError as exc:
        raise IntakeError("password", "The PDF needs a password to open.") from exc
    except pikepdf.PdfError as exc:
        raise IntakeError("damaged", "The PDF is damaged and could not be opened.") from exc
    with pdf:
        pages = len(pdf.pages)
        if pages > max_pages:
            raise IntakeError(
                "too_many_pages", f"The PDF has {pages} pages; the limit is {max_pages}."
            )
        root = pdf.Root
        mark = root.get("/MarkInfo")
        tagged = bool(mark is not None and bool(mark.get("/Marked", False)))
        producer = ""
        try:
            producer = str(pdf.docinfo.get("/Producer", ""))[:200]
        except Exception:
            producer = ""
        return IntakeInfo(
            pages=pages,
            pdf_version=str(pdf.pdf_version),
            encrypted=bool(pdf.is_encrypted),
            tagged=tagged,
            has_struct_tree="/StructTreeRoot" in root,
            has_forms="/AcroForm" in root,
            producer=producer,
        )
