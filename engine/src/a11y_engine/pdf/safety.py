"""Cheap checks at intake, before any heavy reader opens the file.

They read the file's own numbers (page sizes, picture sizes, object count) and measure how far the
drawing instructions inflate without keeping them in memory. A file past a limit is refused with a
plain reason, instead of being handed to readers that would take minutes and gigabytes on it. The
sandbox (sandbox.py) still limits everything after this; these checks only make the common bombs
fail fast and with a clear message.

The same pass lists active content (scripts, launch actions, attached files, rich media, XFA). The
engine never runs any of it and doesn't remove it, because it is the author's; the reviewer and the
client are told it is there.
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass, field
from typing import Any

import pikepdf

_MB = 1024 * 1024
_CHUNK = 256 * 1024
_FORM_DEPTH = 12

_COMPONENTS = {
    "/DeviceGray": 1,
    "/CalGray": 1,
    "/DeviceRGB": 3,
    "/CalRGB": 3,
    "/Lab": 3,
    "/DeviceCMYK": 4,
    "/Indexed": 1,
    "/Separation": 1,
    "/Pattern": 1,
}


class SafetyLimit(Exception):
    """A limit the file is past. `code` and `message` are safe to show to a client."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class SafetyReport:
    content_mb: float = 0.0  # decoded drawing instructions, whole file (Flate and plain only)
    largest_page_content_mb: float = 0.0
    largest_image_mb: float = 0.0
    objects: int = 0
    active_content: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "content_mb": round(self.content_mb, 1),
            "largest_page_content_mb": round(self.largest_page_content_mb, 1),
            "largest_image_mb": round(self.largest_image_mb, 1),
            "objects": self.objects,
            "active_content": self.active_content,
        }


@dataclass(frozen=True)
class SafetyLimits:
    max_page_side_pt: float
    max_content_mb_per_page: int
    max_content_mb_total: int
    max_image_mb: int
    max_objects: int


def _filters(stream: pikepdf.Stream) -> list[str]:
    f = stream.get("/Filter")
    if f is None:
        return []
    if isinstance(f, pikepdf.Array):
        return [str(x) for x in f]
    return [str(f)]


def decoded_size(stream: pikepdf.Stream, cap_bytes: int) -> int | None:
    """Bytes the stream decodes to, counted without keeping them; stops just past `cap_bytes`.

    None when the filters are ones this check doesn't measure (the sandbox covers those)."""
    filters = _filters(stream)
    raw = stream.read_raw_bytes()
    if not filters:
        return len(raw)
    if filters not in (["/FlateDecode"], ["/Fl"]):
        return None
    d = zlib.decompressobj()
    total = 0
    data = raw
    try:
        while data:
            out = d.decompress(data, _CHUNK)
            total += len(out)
            if total > cap_bytes:
                return total
            data = d.unconsumed_tail
            if not out and not data:
                break
        total += len(d.flush())
    except zlib.error:
        return total  # damaged data: what came out is what any reader gets
    return total


def _image_bytes(xo: pikepdf.Stream) -> float:
    try:
        w = int(xo.get("/Width", 0))
        h = int(xo.get("/Height", 0))
    except (TypeError, ValueError):
        return 0.0
    if xo.get("/ImageMask", False):
        return w * h / 8
    try:
        bpc = int(xo.get("/BitsPerComponent", 8))
    except (TypeError, ValueError):
        bpc = 8
    cs = xo.get("/ColorSpace")
    if isinstance(cs, pikepdf.Array) and len(cs) > 0:
        kind = str(cs[0])
        if kind == "/ICCBased":
            try:
                n = int(cs[1].get("/N", 3))
            except (TypeError, ValueError, AttributeError):
                n = 3
        elif kind == "/DeviceN" and len(cs) > 1 and isinstance(cs[1], pikepdf.Array):
            n = len(cs[1])
        else:
            n = _COMPONENTS.get(kind, 3)
    else:
        n = _COMPONENTS.get(str(cs), 3) if cs is not None else 3
    if str(xo.get("/Filter", "")) in ("/JPXDecode",):
        n = max(n, 3)
    return w * h * max(1, n) * max(1, min(bpc, 16)) / 8


class _Scan:
    def __init__(self, limits: SafetyLimits) -> None:
        self.limits = limits
        self.sizes: dict[tuple[int, int], int] = {}  # stream -> decoded bytes, counted once
        self.seen_images: set[tuple[int, int]] = set()
        self.total = 0  # decoded bytes over the whole file, each stream once
        self.report = SafetyReport()

    def _size(self, stream: pikepdf.Stream, cap: int) -> int:
        key = stream.objgen if stream.is_indirect else None
        if key is not None and key in self.sizes:
            return self.sizes[key]
        size = decoded_size(stream, cap) or 0
        if key is not None:
            self.sizes[key] = size
        self.total += size
        return size

    def _resources(self, res: Any, depth: int, on_path: set[tuple[int, int]]) -> int:
        """Decoded bytes of the forms a resource dictionary uses, nested forms included; checks
        each picture on the way."""
        if depth > _FORM_DEPTH or not isinstance(res, pikepdf.Dictionary):
            return 0
        xobjects = res.get("/XObject")
        if not isinstance(xobjects, pikepdf.Dictionary):
            return 0
        cap = self.limits.max_content_mb_per_page * _MB
        total = 0
        for name in list(xobjects.keys())[:5000]:
            xo = xobjects.get(name)
            if not isinstance(xo, pikepdf.Stream):
                continue
            sub = str(xo.get("/Subtype", ""))
            key = xo.objgen if xo.is_indirect else None
            if sub == "/Image":
                if key is not None and key in self.seen_images:
                    continue
                if key is not None:
                    self.seen_images.add(key)
                mb = _image_bytes(xo) / _MB
                self.report.largest_image_mb = max(self.report.largest_image_mb, mb)
                if mb > self.limits.max_image_mb:
                    raise SafetyLimit(
                        "too_complex",
                        f"A picture in the PDF takes {mb:,.0f} MB once opened; "
                        f"the limit is {self.limits.max_image_mb:,} MB.",
                    )
            elif sub == "/Form":
                if key is not None and key in on_path:
                    continue  # a form that draws itself: readers stop, and so do we
                total += self._size(xo, cap)
                if total > cap:
                    return total
                total += self._resources(
                    xo.get("/Resources"), depth + 1, on_path | ({key} if key else set())
                )
        return total

    def page(self, page: pikepdf.Page, number: int) -> None:
        box = page.mediabox
        try:
            unit = float(page.obj.get("/UserUnit", 1) or 1)
            side = max(abs(float(box[2]) - float(box[0])), abs(float(box[3]) - float(box[1])))
        except (TypeError, ValueError, IndexError):
            unit, side = 1.0, 0.0
        if side * unit > self.limits.max_page_side_pt:
            raise SafetyLimit(
                "page_too_large",
                f"Page {number} is {side * unit / 72:,.0f} inches wide or tall; "
                f"the limit is {self.limits.max_page_side_pt / 72:,.0f} inches.",
            )
        cap = self.limits.max_content_mb_per_page * _MB
        contents = page.obj.get("/Contents")
        streams: list[pikepdf.Stream] = []
        if isinstance(contents, pikepdf.Stream):
            streams = [contents]
        elif isinstance(contents, pikepdf.Array):
            streams = [c for c in contents if isinstance(c, pikepdf.Stream)]
        total = 0
        for s in streams:
            total += self._size(s, cap)
            if total > cap:
                break
        if total <= cap:
            total += self._resources(page.obj.get("/Resources"), 0, set())
        mb = total / _MB
        self.report.largest_page_content_mb = max(self.report.largest_page_content_mb, mb)
        if total > cap:
            raise SafetyLimit(
                "too_complex",
                f"Page {number} has more than {self.limits.max_content_mb_per_page} MB of drawing "
                "instructions, more than we can fix.",
            )
        self.report.content_mb = self.total / _MB
        if self.total > self.limits.max_content_mb_total * _MB:
            raise SafetyLimit(
                "too_complex",
                f"The PDF has more than {self.limits.max_content_mb_total} MB of drawing "
                "instructions, more than we can fix.",
            )


def _has_action(obj: Any, kinds: set[str], depth: int = 0) -> set[str]:
    """Action types found in an action dictionary, its /Next chain and an /AA dictionary."""
    found: set[str] = set()
    if depth > 8 or not isinstance(obj, pikepdf.Dictionary):
        return found
    s = str(obj.get("/S", ""))
    if s in kinds:
        found.add(s)
    nxt = obj.get("/Next")
    if isinstance(nxt, pikepdf.Array):
        for n in list(nxt)[:50]:
            found |= _has_action(n, kinds, depth + 1)
    elif nxt is not None:
        found |= _has_action(nxt, kinds, depth + 1)
    return found


def _actions_of(holder: Any, kinds: set[str]) -> set[str]:
    found: set[str] = set()
    if not isinstance(holder, pikepdf.Dictionary):
        return found
    found |= _has_action(holder.get("/A"), kinds)
    aa = holder.get("/AA")
    if isinstance(aa, pikepdf.Dictionary):
        for k in list(aa.keys())[:20]:
            found |= _has_action(aa.get(k), kinds)
    return found


_WORDS = {
    "/JavaScript": "scripts",
    "/Launch": "actions that open other programs or files",
    "/ImportData": "actions that import data",
    "/SubmitForm": "form actions that send data",
    "/RichMedia": "rich media (video, sound or Flash)",
    "/Movie": "rich media (video, sound or Flash)",
    "/Sound": "rich media (video, sound or Flash)",
    "/Screen": "rich media (video, sound or Flash)",
    "/3D": "3D content",
    "/FileAttachment": "attached files",
}


def active_content(pdf: pikepdf.Pdf, max_pages: int = 500) -> list[str]:
    """Plain names of the kinds of active content in the file, without running any of it."""
    kinds = {"/JavaScript", "/Launch", "/ImportData", "/SubmitForm", "/Rendition"}
    found: set[str] = set()
    root = pdf.Root
    names = root.get("/Names")
    if isinstance(names, pikepdf.Dictionary):
        if "/JavaScript" in names:
            found.add("/JavaScript")
        if "/EmbeddedFiles" in names:
            found.add("/FileAttachment")
    oa = root.get("/OpenAction")
    found |= _has_action(oa, kinds)
    found |= _actions_of(root, kinds)
    form = root.get("/AcroForm")
    xfa = isinstance(form, pikepdf.Dictionary) and "/XFA" in form
    if isinstance(form, pikepdf.Dictionary):
        fields = form.get("/Fields")
        stack = list(fields)[:2000] if isinstance(fields, pikepdf.Array) else []
        visited = 0
        while stack and visited < 5000:
            f = stack.pop()
            visited += 1
            found |= _actions_of(f, kinds)
            kids = f.get("/Kids") if isinstance(f, pikepdf.Dictionary) else None
            if isinstance(kids, pikepdf.Array):
                stack.extend(list(kids)[:500])
    for i, page in enumerate(pdf.pages):
        if i >= max_pages:
            break
        found |= _actions_of(page.obj, kinds)
        annots = page.obj.get("/Annots")
        if not isinstance(annots, pikepdf.Array):
            continue
        for a in list(annots)[:2000]:
            if not isinstance(a, pikepdf.Dictionary):
                continue
            sub = str(a.get("/Subtype", ""))
            if sub in _WORDS:
                found.add(sub)
            found |= _actions_of(a, kinds)
    if "/Rendition" in found:
        found.discard("/Rendition")
        found.add("/RichMedia")
    words = sorted({_WORDS[k] for k in found if k in _WORDS})
    if xfa:
        words.append("an XFA form (a form some readers draw from data, not from the pages)")
    return words


def scan(pdf: pikepdf.Pdf, limits: SafetyLimits) -> SafetyReport:
    """Raise SafetyLimit for the first limit the file is past; otherwise say what was found."""
    try:
        objects = int(pdf.trailer.get("/Size", 0))
    except (TypeError, ValueError):
        objects = 0
    s = _Scan(limits)
    s.report.objects = objects
    if objects > limits.max_objects:
        raise SafetyLimit(
            "too_complex",
            f"The PDF is made of {objects:,} objects; the limit is {limits.max_objects:,}.",
        )
    for i, page in enumerate(pdf.pages):
        s.page(page, i + 1)
    try:
        s.report.active_content = active_content(pdf)
    except (pikepdf.PdfError, RecursionError, ValueError, TypeError):
        s.report.active_content = ["content we could not inspect"]
    return s.report
