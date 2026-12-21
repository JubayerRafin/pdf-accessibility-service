"""Safe handling of what clients send: file names, PDF sniffing and ZIP expansion.

Nothing from an upload is ever run or used as a path. Files are stored under random keys; the
name a client gave a file is kept only to show it back and to name the download. ZIPs are read
with hard limits on entry count, sizes and compression ratio, and only PDF and Word (.docx)
entries are taken.
"""

from __future__ import annotations

import re
import stat
import unicodedata
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from a11y_engine.word.package import sniff_word

PDF_MAGIC = b"%PDF-"
ZIP_MAGIC = b"PK\x03\x04"
_CHUNK = 1024 * 1024


def display_name(raw: str, fallback: str = "document.pdf", max_len: int = 150) -> str:
    """The last part of a client's file name, with control and odd characters removed."""
    name = PurePosixPath(raw.replace("\\", "/")).name
    name = unicodedata.normalize("NFC", name)
    name = "".join(ch for ch in name if unicodedata.category(ch)[0] != "C")
    name = re.sub(r"\s+", " ", name).strip().strip(".")
    if not name:
        return fallback
    if len(name) > max_len:
        stem, dot, ext = name.rpartition(".")
        if dot and len(ext) <= 5:
            name = stem[: max_len - len(ext) - 1] + dot + ext
        else:
            name = name[:max_len]
    return name


def download_name(name: str | None, suffix: str) -> str:
    """`Annual report.pdf` -> `Annual report-accessible.pdf` (suffix includes the extension)."""
    stem = display_name(name or "document.pdf")
    if stem.lower().endswith(".pdf"):
        stem = stem[:-4]
    elif stem.lower().endswith(".docx"):
        stem = stem[:-5]
    return f"{stem or 'document'}{suffix}"


def sniff(path: Path) -> str:
    """'pdf', 'zip' or '' from the first bytes, never from the name."""
    with path.open("rb") as fh:
        head = fh.read(1024)
    if head.startswith(ZIP_MAGIC):
        return "zip"
    if PDF_MAGIC in head:
        return "pdf"
    return ""


@dataclass
class ZipLimits:
    max_entries: int
    max_file_bytes: int
    max_total_bytes: int
    max_ratio: int
    max_pdfs: int


@dataclass
class ZipResult:
    pdfs: list[tuple[str, Path]] = field(default_factory=list)  # (display name, extracted file)
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (display name, reason)


class ZipRejected(Exception):
    """The whole ZIP is refused; `reason` is safe to show to the client."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def expand_zip(src: Path, out_dir: Path, limits: ZipLimits) -> ZipResult:
    """Copy the PDFs out of a ZIP into `out_dir` under numbered names, within the limits."""
    try:
        zf = zipfile.ZipFile(src)
    except (zipfile.BadZipFile, OSError) as exc:
        raise ZipRejected("The ZIP file is damaged and could not be opened.") from exc
    result = ZipResult()
    total = 0
    with zf:
        infos = zf.infolist()
        if len(infos) > limits.max_entries:
            raise ZipRejected(f"The ZIP holds more than {limits.max_entries} entries.")
        for n, info in enumerate(infos):
            name = display_name(info.filename, fallback=f"file-{n + 1}.pdf")
            if info.is_dir():
                continue
            parts = PurePosixPath(info.filename.replace("\\", "/")).parts
            if any(p.startswith(".") or p == "__MACOSX" for p in parts):
                continue  # system files that macOS and editors add
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
                result.skipped.append((name, "Links inside a ZIP are not followed."))
                continue
            is_word = name.lower().endswith(".docx")
            if not name.lower().endswith(".pdf") and not is_word:
                result.skipped.append((name, "Not a PDF or Word (.docx) file."))
                continue
            if info.flag_bits & 0x1:
                result.skipped.append((name, "The file is password-protected inside the ZIP."))
                continue
            if info.file_size > limits.max_file_bytes:
                mb = limits.max_file_bytes // (1024 * 1024)
                result.skipped.append((name, f"The file is larger than {mb} MB."))
                continue
            if info.file_size > limits.max_ratio * max(info.compress_size, 1) + _CHUNK:
                raise ZipRejected("The ZIP looks unsafe (a file inside expands far too much).")
            if total + info.file_size > limits.max_total_bytes:
                raise ZipRejected("The files in the ZIP add up to more than the limit.")
            if len(result.pdfs) >= limits.max_pdfs:
                result.skipped.append((name, f"Only {limits.max_pdfs} files fit in one batch."))
                continue
            dst = out_dir / f"entry-{n:04d}.{'docx' if is_word else 'pdf'}"
            written = _copy_entry(zf, info, dst, limits.max_file_bytes)
            if written is None:
                dst.unlink(missing_ok=True)
                raise ZipRejected("The ZIP looks unsafe (a file is bigger than it says).")
            total += written
            if is_word and sniff_word(dst) != "docx":
                dst.unlink(missing_ok=True)
                result.skipped.append((name, "The file is named .docx but is not a Word file."))
                continue
            if not is_word and sniff(dst) != "pdf":
                dst.unlink(missing_ok=True)
                result.skipped.append((name, "The file is named .pdf but is not a PDF."))
                continue
            result.pdfs.append((name, dst))
    return result


def _copy_entry(zf: zipfile.ZipFile, info: zipfile.ZipInfo, dst: Path, cap: int) -> int | None:
    """Stream one entry out, counting real bytes rather than trusting the header."""
    limit = min(info.file_size, cap)
    written = 0
    with zf.open(info) as fin, dst.open("wb") as fout:
        while chunk := fin.read(_CHUNK):
            written += len(chunk)
            if written > limit:
                return None
            fout.write(chunk)
    return written
