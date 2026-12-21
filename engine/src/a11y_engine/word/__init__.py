"""Word (.docx) files: check, fix what is safe, and make a tagged PDF (ADR 22)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from a11y_engine.word.check import RULES, CheckResult, Finding, check
from a11y_engine.word.convert import ConvertError, to_pdf
from a11y_engine.word.fix import AltDrafter, WordFixReport, fix_word
from a11y_engine.word.model import read_doc
from a11y_engine.word.package import WordLimits, WordPackage, WordRejected, open_word, sniff_word

__all__ = [
    "RULES",
    "AltDrafter",
    "CheckResult",
    "ConvertError",
    "Finding",
    "WordFixReport",
    "WordLimits",
    "WordPackage",
    "WordRejected",
    "WordResult",
    "check",
    "check_word",
    "fix_word",
    "open_word",
    "read_doc",
    "run_word",
    "sniff_word",
    "to_pdf",
]


@dataclass
class WordResult:
    fixed_docx: Path
    pdf: Path
    report: WordFixReport


def check_word(path: Path, limits: WordLimits | None = None) -> CheckResult:
    """The checks alone, on the file as it is."""
    return check(read_doc(open_word(path, limits)))


def run_word(
    path: Path,
    work_dir: Path,
    file_name: str = "",
    drafter: AltDrafter | None = None,
    soffice: str = "",
    timeout_s: int = 180,
    limits: WordLimits | None = None,
    max_pictures: int = 40,
) -> WordResult:
    """Open, check, fix, save the fixed .docx and turn it into a tagged PDF."""
    pkg = open_word(path, limits)
    report = fix_word(pkg, file_name, drafter, max_pictures)
    work_dir.mkdir(parents=True, exist_ok=True)
    fixed = work_dir / "fixed.docx"
    pkg.save(fixed)
    pdf = to_pdf(fixed, work_dir / "convert", soffice, timeout_s)
    return WordResult(fixed, pdf, report)
