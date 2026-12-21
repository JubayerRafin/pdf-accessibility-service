"""Intake: decide whether a file can enter the pipeline at all."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pikepdf

from a11y_engine.pdf.safety import SafetyLimit, SafetyLimits, SafetyReport, scan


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
    # qpdf had to rebuild a damaged cross-reference table to open the file
    repaired: bool = False
    # qpdf only met small faults that lose nothing (a key written twice): a clean copy is
    # used, without warning the reviewer that the file was damaged
    tidied: bool = False
    safety: SafetyReport = field(default_factory=SafetyReport)


# qpdf warnings about faults that lose nothing when the file is written again
_MINOR = ("dictionary has duplicated key",)


def _minor(warning: str) -> bool:
    return any(m in warning for m in _MINOR)


def inspect(
    path: Path,
    max_pages: int,
    max_bytes: int,
    limits: SafetyLimits | None = None,
    repaired_out: Path | None = None,
) -> IntakeInfo:
    """Can the file enter the pipeline? With `limits`, the safety checks run too; with
    `repaired_out`, a file qpdf had to repair is written there, clean, for the next stages."""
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
    except (pikepdf.PdfError, RecursionError, ValueError) as exc:
        raise IntakeError("damaged", "The PDF is damaged and could not be opened.") from exc
    with pdf:
        try:
            pages = len(pdf.pages)
        except (pikepdf.PdfError, RecursionError, ValueError) as exc:
            raise IntakeError("damaged", "The PDF is damaged and could not be opened.") from exc
        if pages == 0:
            raise IntakeError("no_pages", "The PDF has no pages we could read.")
        if pages > max_pages:
            raise IntakeError(
                "too_many_pages", f"The PDF has {pages} pages; the limit is {max_pages}."
            )
        report = SafetyReport()
        if limits is not None:
            try:
                report = scan(pdf, limits)
            except SafetyLimit as exc:
                raise IntakeError(exc.code, exc.message) from exc
            except (pikepdf.PdfError, RecursionError) as exc:
                raise IntakeError("damaged", "The PDF is damaged and could not be opened.") from exc
        warnings = pdf.get_warnings()
        repaired = any(not _minor(w) for w in warnings)
        tidied = bool(warnings) and not repaired
        if (repaired or tidied) and repaired_out is not None:
            try:
                if "/Size" not in pdf.trailer:
                    # a trailer rebuilt from scratch can lack /Size; qpdf then writes none,
                    # and the copy is damaged again. Any value makes qpdf write the right one.
                    pdf.trailer.Size = 1
                pdf.save(repaired_out)
            except (pikepdf.PdfError, RecursionError, ValueError) as exc:
                raise IntakeError(
                    "damaged", "The PDF is damaged and could not be repaired."
                ) from exc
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
            repaired=repaired,
            tidied=tidied,
            safety=report,
        )
