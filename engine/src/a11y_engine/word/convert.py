"""Word to tagged PDF with LibreOffice, on the CPU, with no network and no macros.

LibreOffice's PDF export writes the structure tree from the document itself: heading levels,
lists, tables with their header rows, pictures with their alternative text, links, the title
and the language. With "PDF/UA" on, it also writes the metadata and the setting that shows
the title. Each run gets its own LibreOffice profile in the job's folder, so runs never share
state, and the process is killed when it takes too long.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import signal
import subprocess
from pathlib import Path


class ConvertError(RuntimeError):
    """LibreOffice could not make a PDF. `code` is stable."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


EXPORT_OPTIONS: dict[str, tuple[str, object]] = {
    "UseTaggedPDF": ("boolean", True),
    "PDFUACompliance": ("boolean", True),
    "ExportBookmarks": ("boolean", True),
    "ExportFormFields": ("boolean", True),
    "ExportNotes": ("boolean", False),
    "ExportNotesInMargin": ("boolean", False),
    "IsSkipEmptyPages": ("boolean", False),
    "ReduceImageResolution": ("boolean", False),
    "Quality": ("long", 95),
    "SelectPdfVersion": ("long", 0),
}


def filter_string() -> str:
    opts = {
        k: {"type": t, "value": str(v).lower() if t == "boolean" else str(v)}
        for k, (t, v) in EXPORT_OPTIONS.items()
    }
    return "pdf:writer_pdf_Export:" + json.dumps(opts, separators=(",", ":"))


def find_soffice(cmd: str = "") -> str | None:
    if cmd:
        return cmd if shutil.which(cmd) or Path(cmd).is_file() else None
    for name in ("soffice", "libreoffice"):
        found = shutil.which(name)
        if found:
            return found
    for path in ("/usr/lib/libreoffice/program/soffice", "/opt/libreoffice/program/soffice"):
        if Path(path).is_file():
            return path
    return None


def to_pdf(docx: Path, out_dir: Path, soffice: str = "", timeout_s: int = 180) -> Path:
    """Convert `docx` to a tagged PDF in `out_dir`; returns the PDF's path."""
    exe = find_soffice(soffice)
    if exe is None:
        raise ConvertError("no_converter", "LibreOffice is not installed on this server.")
    out_dir.mkdir(parents=True, exist_ok=True)
    profile = out_dir / "lo-profile"
    profile.mkdir(exist_ok=True)
    src = out_dir / "convert-input.docx"
    shutil.copyfile(docx, src)
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(out_dir),
        "LANG": "C.UTF-8",
        "SAL_USE_VCLPLUGIN": "svp",
        "TMPDIR": str(out_dir),
    }
    args = [
        exe,
        f"-env:UserInstallation={profile.resolve().as_uri()}",
        "--headless",
        "--invisible",
        "--norestore",
        "--nolockcheck",
        "--nodefault",
        "--nologo",
        "--convert-to",
        filter_string(),
        "--outdir",
        str(out_dir),
        str(src),
    ]
    try:
        proc = subprocess.Popen(
            args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, process_group=0
        )
    except OSError as exc:
        raise ConvertError("no_converter", "LibreOffice could not be started.") from exc
    try:
        proc.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired as exc:
        _kill(proc)
        raise ConvertError("too_slow", "The Word file took too long to turn into a PDF.") from exc
    finally:
        _kill(proc)
    pdf = out_dir / "convert-input.pdf"
    if proc.returncode != 0 or not pdf.is_file() or pdf.stat().st_size == 0:
        raise ConvertError("convert_failed", "The Word file could not be turned into a PDF.")
    src.unlink(missing_ok=True)
    shutil.rmtree(profile, ignore_errors=True)
    return pdf


def _kill(proc: subprocess.Popen[bytes]) -> None:
    """End LibreOffice and anything it started (its own process group; it stays in the job's
    session, so the sandbox counts its memory and stops it with the job)."""
    if proc.poll() is None:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
