"""Opening a client's Word file safely, and writing a changed copy that keeps everything else.

A .docx file is a ZIP of XML parts. Nothing in it is ever run: the ZIP is read with limits on
entry count, sizes and compression ratio, XML is parsed with entities, DTDs and network access
off, and files with macros are refused. Parts the engine does not change are copied byte for
byte, in their order, so the client's file stays as it was apart from the listed fixes.
"""

from __future__ import annotations

import posixpath
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree

ZIP_MAGIC = b"PK\x03\x04"
OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
OFFICE_DOC = R + "/officeDocument"
STRICT = "http://purl.oclc.org/ooxml/"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
WORD_MAIN_TYPES = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.template.main+xml",
)
MACRO_TYPES = ("macroenabled", "vbaproject", "vbadata")

NS = {
    "w": W,
    "r": R,
    "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "pic": "http://schemas.openxmlformats.org/drawingml/2006/picture",
    "v": "urn:schemas-microsoft-com:vml",
    "o": "urn:schemas-microsoft-com:office:office",
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
    "wps": "http://schemas.microsoft.com/office/word/2010/wordprocessingShape",
    "adec": "http://schemas.microsoft.com/office/drawing/2017/decorative",
    "cp": "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
    "dc": "http://purl.org/dc/elements/1.1/",
    "rel": PKG_REL,
    "ct": CT,
}


class WordRejected(Exception):
    """The file can't be taken. `code` is stable; `message` is safe to show to clients."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class WordLimits:
    max_bytes: int = 50 * 1024 * 1024
    max_entries: int = 3000
    max_total_bytes: int = 400 * 1024 * 1024  # all parts, uncompressed
    max_xml_bytes: int = 60 * 1024 * 1024  # one XML part, uncompressed
    max_ratio: int = 500  # pictures such as EMF compress far better than text


def _parser() -> etree.XMLParser:
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        dtd_validation=False,
        huge_tree=False,
        remove_blank_text=False,
    )


def parse_xml(data: bytes) -> etree._Element:
    """XML from a client's file: no entities, no DTD, no network, no billion laughs."""
    if b"<!DOCTYPE" in data[:4096] or b"<!ENTITY" in data:
        raise WordRejected("damaged", "The Word file is damaged and could not be opened.")
    try:
        return etree.fromstring(data, _parser())
    except etree.XMLSyntaxError as exc:
        raise WordRejected("damaged", "The Word file is damaged and could not be opened.") from exc


def to_bytes(root: etree._Element) -> bytes:
    return bytes(etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True))


def sniff_word(path: Path) -> str:
    """'docx' for a Word document, 'doc' for the old binary format or a password-protected
    Word file (both are OLE containers), '' otherwise. Decided from the bytes, never the name."""
    with path.open("rb") as fh:
        head = fh.read(8)
    if head.startswith(OLE_MAGIC):
        return "ole"
    if not head.startswith(ZIP_MAGIC):
        return ""
    try:
        with zipfile.ZipFile(path) as zf:
            names = set(zf.namelist())
            if "[Content_Types].xml" not in names:
                return ""
            ct = (
                zf.read("[Content_Types].xml")
                if zf.getinfo("[Content_Types].xml").file_size < (4 * 1024 * 1024)
                else b""
            )
    except (zipfile.BadZipFile, OSError, KeyError):
        return ""
    if b"wordprocessingml" in ct or b"ms-word" in ct:
        return "docx"
    return ""


def ole_kind(path: Path) -> str:
    """'password' for a password-protected Office file, 'doc' for the old Word format."""
    with path.open("rb") as fh:
        data = fh.read(4 * 1024 * 1024)
    if (
        "EncryptionInfo".encode("utf-16-le") in data
        or "EncryptedPackage".encode("utf-16-le") in data
    ):
        return "password"
    return "doc"


@dataclass
class WordPackage:
    """The parts of one .docx, read once. `xml(name)` parses a part; `set_xml` marks it changed."""

    path: Path
    infos: list[zipfile.ZipInfo]
    raw: dict[str, bytes]
    main: str  # the main document part, usually word/document.xml
    changed: dict[str, bytes] = field(default_factory=dict)
    _trees: dict[str, etree._Element] = field(default_factory=dict)

    def has(self, name: str) -> bool:
        return name in self.raw or name in self.changed

    def xml(self, name: str) -> etree._Element | None:
        if name in self._trees:
            return self._trees[name]
        data = self.changed.get(name, self.raw.get(name))
        if data is None:
            return None
        self._trees[name] = parse_xml(data)
        return self._trees[name]

    def set_xml(self, name: str, root: etree._Element) -> None:
        self._trees[name] = root
        self.changed[name] = to_bytes(root)

    def add_part(self, name: str, data: bytes) -> None:
        self.changed[name] = data

    def rels(self, part: str) -> dict[str, tuple[str, str, bool]]:
        """Relationships of a part: id -> (type, target path or URL, external)."""
        folder, base = posixpath.split(part)
        rels_name = posixpath.join(folder, "_rels", base + ".rels")
        root = self.xml(rels_name)
        out: dict[str, tuple[str, str, bool]] = {}
        if root is None:
            return out
        for rel in root.iterfind("rel:Relationship", NS):
            rid, typ, target = rel.get("Id", ""), rel.get("Type", ""), rel.get("Target", "")
            external = rel.get("TargetMode", "") == "External"
            if not external:
                target = posixpath.normpath(posixpath.join(folder, target)).lstrip("/")
                if target.startswith("../"):
                    target = target[3:]
            out[rid] = (typ, target, external)
        return out

    def save(self, out: Path) -> None:
        """Write the package with the changed parts; every other entry is copied as it was."""
        with zipfile.ZipFile(self.path) as zin, zipfile.ZipFile(out, "w") as zout:
            done: set[str] = set()
            for info in zin.infolist():
                if info.filename in done:
                    continue
                done.add(info.filename)
                if info.is_dir():
                    zout.writestr(info, b"")
                    continue
                data = self.changed.get(info.filename)
                if data is None:
                    data = self.raw[info.filename]
                    zout.writestr(info, data, compress_type=info.compress_type)
                else:
                    zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                    zi.external_attr = info.external_attr
                    zout.writestr(zi, data, compress_type=zipfile.ZIP_DEFLATED)
            for name, data in self.changed.items():
                if name not in done:
                    zout.writestr(name, data, compress_type=zipfile.ZIP_DEFLATED)


def open_word(path: Path, limits: WordLimits | None = None) -> WordPackage:
    """Read a .docx within the limits, or raise WordRejected with words for the client."""
    limits = limits or WordLimits()
    size = path.stat().st_size
    if size == 0:
        raise WordRejected("empty", "The file is empty.")
    if size > limits.max_bytes:
        raise WordRejected(
            "too_large", f"The file is larger than {limits.max_bytes // (1024 * 1024)} MB."
        )
    kind = sniff_word(path)
    if kind == "ole":
        if ole_kind(path) == "password":
            raise WordRejected(
                "password",
                "The Word file needs a password to open. Please send it without a password.",
            )
        raise WordRejected(
            "old_word_format",
            "This is an older Word file (.doc). Open it in Word and save it as a Word "
            "Document (.docx), then send it again.",
        )
    if kind != "docx":
        if _is_odt(path):
            raise WordRejected(
                "odt",
                "This is an OpenDocument text file, named .docx. Open it and save it as a Word "
                "Document (.docx), or send it as a PDF.",
            )
        raise WordRejected("not_word", "The file is not a Word document (.docx).")
    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise WordRejected("damaged", "The Word file is damaged and could not be opened.") from exc
    raw: dict[str, bytes] = {}
    total = 0
    with zf:
        infos = zf.infolist()
        if len(infos) > limits.max_entries:
            raise WordRejected("too_complex", "The Word file holds too many parts to check safely.")
        for info in infos:
            if info.is_dir():
                continue
            if info.flag_bits & 0x1:
                raise WordRejected(
                    "password",
                    "The Word file needs a password to open. Please send it without a password.",
                )
            low = info.filename.lower()
            if "vbaproject" in low or (low.endswith(".bin") and "vba" in low):
                raise _macros()
            is_xml = low.endswith((".xml", ".rels"))
            if is_xml and info.file_size > limits.max_xml_bytes:
                raise WordRejected("too_complex", "A part of the Word file is too large to check.")
            if info.file_size > limits.max_ratio * max(info.compress_size, 1) + 1024 * 1024:
                raise WordRejected(
                    "unsafe", "The Word file looks unsafe (a part expands too much)."
                )
            total += info.file_size
            if total > limits.max_total_bytes:
                raise WordRejected("too_complex", "The Word file is too large to check safely.")
            try:
                data = _read_capped(zf, info, info.file_size)
            except (zipfile.BadZipFile, OSError, EOFError) as exc:
                raise WordRejected(
                    "damaged", "The Word file is damaged and could not be opened."
                ) from exc
            if data is None:
                raise WordRejected(
                    "unsafe", "The Word file looks unsafe (a part is bigger than it says)."
                )
            if is_xml and (b"<!DOCTYPE" in data[:4096] or b"<!ENTITY" in data):
                raise WordRejected("damaged", "The Word file is damaged and could not be opened.")
            raw.setdefault(info.filename, data)
    pkg = WordPackage(path, [i for i in infos if not i.is_dir()], raw, "")
    ct = pkg.xml("[Content_Types].xml")
    if ct is None:
        raise WordRejected("not_word", "The file is not a Word document (.docx).")
    types = [
        (o.get("PartName", ""), o.get("ContentType", "").lower())
        for o in ct.iterfind("ct:Override", NS)
    ] + [
        (d.get("Extension", ""), d.get("ContentType", "").lower())
        for d in ct.iterfind("ct:Default", NS)
    ]
    if any(any(m in t for m in MACRO_TYPES) for _, t in types):
        raise _macros()
    main = ""
    for rid, (typ, target, external) in pkg.rels("").items():
        del rid
        if typ == OFFICE_DOC and not external:
            main = target
    if any(t.startswith(STRICT) for t, _, _ in pkg.rels("").values()):
        raise WordRejected(
            "strict_format",
            "The Word file is saved as Strict Open XML. Open it in Word and save it as a Word "
            "Document (.docx), then send it again.",
        )
    if not main:
        main = next((n.lstrip("/") for n, t in types if t in WORD_MAIN_TYPES), "word/document.xml")
    if main not in raw:
        raise WordRejected("not_word", "The file is not a Word document (.docx).")
    pkg.main = main
    root = pkg.xml(main)
    if root is None or root.find("w:body", NS) is None:
        raise WordRejected("damaged", "The Word file is damaged and could not be opened.")
    return pkg


def _is_odt(path: Path) -> bool:
    try:
        with zipfile.ZipFile(path) as zf:
            info = zf.getinfo("mimetype")
            return info.file_size < 100 and zf.read(info).startswith(
                b"application/vnd.oasis.opendocument"
            )
    except (zipfile.BadZipFile, OSError, KeyError):
        return False


def _macros() -> WordRejected:
    return WordRejected(
        "macros",
        "The Word file contains macros. We don't open files with macros. Save it as a regular "
        "Word Document (.docx) and send it again.",
    )


def _read_capped(zf: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int) -> bytes | None:
    chunks: list[bytes] = []
    got = 0
    with zf.open(info) as fh:
        while chunk := fh.read(1024 * 1024):
            got += len(chunk)
            if got > limit:
                return None
            chunks.append(chunk)
    return b"".join(chunks)
