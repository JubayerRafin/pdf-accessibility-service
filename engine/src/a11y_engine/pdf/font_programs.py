"""Add the letters an embedded font program is missing, when they draw nothing anyway.

veraPDF rules 7.21.4.1-2 (an embedded font must define every glyph the page draws) and
7.21.5-1 (the widths in the font dictionary and in the font program must agree) fail together
when a page draws a code whose glyph the embedded subset left out. The usual case is a space
(code 32) that a later tool added to the text of a LaTeX paper so that words extract with
spaces between them, while the subset font from TeX never had a space glyph.

A viewer draws a missing glyph with the font's .notdef glyph. When .notdef has no outline,
the page shows nothing there, and only the text dictionary's width moves the pen. So the fix
adds a glyph with the missing name, no outline and the width the font dictionary states, to
the font program (Type 1 or CFF), and lists it in /CharSet. The page draws the same pixels,
which this module checks by rendering every page before and after; any difference puts every
font back as it was.

Left alone, with the reason for the reviewer: fonts whose .notdef draws something (a box
would disappear), TrueType and composite fonts, fonts that choose letters through their own
built-in encoding for a code the program doesn't encode, and programs we can't read.
See docs/decisions/0015-remaining-verapdf-failures.md.
"""

from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import pikepdf
from fontTools.cffLib import CFFFontSet
from fontTools.misc import eexec
from fontTools.misc.psCharStrings import T1CharString, T2CharString
from fontTools.pens.boundsPen import BoundsPen

from a11y_engine.pdf.embed_fonts import BASE_ENCODINGS, code_names, font_uses

log = logging.getLogger(__name__)


@dataclass
class GlyphFix:
    font: str
    object: str
    pages: list[int]
    glyphs: list[str] = field(default_factory=list)  # names added
    reason: str = ""  # why it was left alone (empty when fixed)

    def as_dict(self) -> dict[str, Any]:
        return {
            "font": self.font,
            "object": self.object,
            "pages": self.pages,
            "glyphs": self.glyphs,
            "reason": self.reason,
        }


@dataclass
class GlyphReport:
    fixed: list[GlyphFix] = field(default_factory=list)
    left: list[GlyphFix] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(self.fixed)

    def open_items(self) -> list[str]:
        out = []
        for d in self.left:
            pages = ", ".join(str(p) for p in d.pages[:8]) + ("..." if len(d.pages) > 8 else "")
            out.append(
                f"Font {d.font} (page {pages}) draws letters its embedded program doesn't have "
                f"({', '.join(d.glyphs[:6])}): {d.reason}. veraPDF will keep reporting rules "
                "7.21.4.1-2 and 7.21.5-1 until the source file is exported again."
            )
        return out

    def as_dict(self) -> dict[str, Any]:
        return {
            "fixed": [d.as_dict() for d in self.fixed],
            "left": [d.as_dict() for d in self.left],
        }


class _NoFont:
    """fontTools compiles CFF tables inside an OpenType font; a bare CFF has none."""

    recalcBBoxes = False


class _Unsupported(Exception):
    """A font program this module does not change; the message is the reason."""


# ---------------------------------------------------------------- widths


def _stated_width(font: pikepdf.Dictionary, code: int) -> float:
    widths = font.get("/Widths")
    fd = font.get("/FontDescriptor")
    missing = float(fd.get("/MissingWidth", 0)) if isinstance(fd, pikepdf.Dictionary) else 0.0
    if isinstance(widths, pikepdf.Array):
        first = int(font.get("/FirstChar", 0))
        if first <= code < first + len(widths):
            return float(widths[code - first])
    return missing


def _font_matrix_scale(top: Any) -> float:
    """Glyph units per 1/1000 em (CFF FontMatrix, normally 0.001 -> 1)."""
    fm = getattr(top, "FontMatrix", None) or [0.001, 0, 0, 0.001, 0, 0]
    return 0.001 / float(fm[0]) if fm[0] else 1.0


# ---------------------------------------------------------------- CFF (FontFile3 /Type1C)


def _cff_add(data: bytes, widths: dict[str, float]) -> bytes:
    cff = CFFFontSet()
    cff.decompile(io.BytesIO(data), None)
    top = cff[cff.fontNames[0]]
    if hasattr(top, "ROS"):
        raise _Unsupported("it is a CID-keyed font program")
    cs = top.CharStrings
    pen = BoundsPen(None)
    cs[".notdef"].draw(pen)
    if pen.bounds is not None:
        raise _Unsupported("its .notdef glyph draws a shape, which would disappear")
    if not getattr(cs, "charStringsAreIndexed", False):
        raise _Unsupported("its glyphs are not stored by index")
    priv = top.Private
    nominal = float(getattr(priv, "nominalWidthX", 0) or 0)
    default = float(getattr(priv, "defaultWidthX", 0) or 0)
    scale = _font_matrix_scale(top)
    for name, w in sorted(widths.items()):
        width = round(w * scale)
        program: list[Any] = ["endchar"] if width == default else [width - nominal, "endchar"]
        glyph = T2CharString(program=program, private=priv, globalSubrs=cff.GlobalSubrs)
        cs.charStrings[name] = len(cs.charStringsIndex)
        cs.charStringsIndex.append(glyph)
        top.charset.append(name)
    out = io.BytesIO()
    cff.compile(out, _NoFont())
    return out.getvalue()


# ---------------------------------------------------------------- Type 1 (FontFile)

_CHARSTRINGS = re.compile(rb"/CharStrings\s+(\d+)\s+dict\s+dup\s+begin\s")
_ENTRY = re.compile(rb"\s*/([^\s/\[\]{}()<>]+)\s+(\d+)\s+(\S+) ")
_LENIV = re.compile(rb"/lenIV\s+(-?\d+)")
_DUP = re.compile(rb"dup\s+(\d+)\s*/([^\s/\[\]{}()<>]+)\s+put")


@dataclass
class _Type1:
    clear: bytes
    prefix: bytes  # the 4 random bytes before the eexec text
    text: bytes  # decrypted eexec text after the prefix
    trailer: bytes
    names: dict[str, bytes]  # glyph name -> encrypted charstring
    start: int  # offset in text right after "/CharStrings n dict dup begin" + whitespace
    count_span: tuple[int, int]
    rd: bytes
    nd: bytes
    len_iv: int


def _type1(stream: pikepdf.Stream) -> _Type1:
    data = stream.read_bytes()
    l1 = int(stream.get("/Length1", 0))
    l2 = int(stream.get("/Length2", 0))
    if not l1 or not l2 or l1 + l2 > len(data):
        raise _Unsupported("its Type 1 program lengths are missing or wrong")
    clear, enc, trailer = data[:l1], data[l1 : l1 + l2], data[l1 + l2 :]
    if re.fullmatch(rb"[0-9A-Fa-f\s]+", enc[:64] or b"x"):
        raise _Unsupported("its Type 1 program is hex-encoded")
    plain, _ = eexec.decrypt(enc, 55665)
    prefix, text = plain[:4], plain[4:]
    m = _CHARSTRINGS.search(text)
    if m is None:
        raise _Unsupported("its Type 1 program has no readable glyph table")
    iv = _LENIV.search(text[: m.start()])
    len_iv = int(iv.group(1)) if iv else 4
    names: dict[str, bytes] = {}
    pos = m.end()
    rd = nd = b""
    while True:
        e = _ENTRY.match(text, pos)
        if e is None:
            break
        name, n, tok = e.group(1).decode("latin-1"), int(e.group(2)), e.group(3)
        rd = rd or tok
        body = text[e.end() : e.end() + n]
        if len(body) != n:
            raise _Unsupported("its Type 1 glyph table is cut off")
        names[name] = body
        rest = text[e.end() + n :]
        t = re.match(rb"\s*(\S+)", rest)
        if t is None:
            break
        nd = nd or t.group(1)
        pos = e.end() + n + t.end()
    if not names or not rd or not nd:
        raise _Unsupported("its Type 1 glyph table could not be read")
    return _Type1(clear, prefix, text, trailer, names, m.end(), m.span(1), rd, nd, len_iv)


def _t1_program(t1: _Type1, name: str) -> list[Any]:
    data = t1.names[name]
    if t1.len_iv >= 0:
        data, _ = eexec.decrypt(data, 4330)
        data = data[t1.len_iv :]
    cs = T1CharString(data)
    cs.decompile()
    return list(cs.program)


def _t1_draws(program: list[Any]) -> bool:
    """Does a Type 1 charstring draw anything? Without running it: any path or subroutine
    operator other than the width and the end counts as drawing."""
    quiet = {
        *("hsbw", "sbw", "endchar", "div", "pop"),  # width, and arithmetic for it
        *("hstem", "vstem", "hstem3", "vstem3", "dotsection"),  # hints
    }
    return any(isinstance(t, str) and t not in quiet for t in program)


def _t1_add(stream: pikepdf.Stream, widths: dict[str, float]) -> bytes:
    t1 = _type1(stream)
    if ".notdef" not in t1.names or _t1_draws(_t1_program(t1, ".notdef")):
        raise _Unsupported("its .notdef glyph draws a shape, which would disappear")
    added = b""
    for name, w in sorted(widths.items()):
        cs = T1CharString(program=[0, round(w), "hsbw", "endchar"])
        cs.compile()
        body = bytes(cs.bytecode)
        if t1.len_iv >= 0:
            body = eexec.encrypt(b"\0" * t1.len_iv + body, 4330)[0]
        added += b"/" + name.encode("latin-1") + b" %d " % len(body) + t1.rd + b" " + body
        added += b" " + t1.nd + b"\n"
    a, b = t1.count_span
    text = t1.text
    count = int(text[a:b]) + len(widths)
    start = t1.start + (len(str(count)) - (b - a))
    text = text[:a] + str(count).encode() + text[b:]
    text = text[:start] + added + text[start:]
    enc, _ = eexec.encrypt(t1.prefix + text, 55665)
    stream.write(t1.clear + enc + t1.trailer)
    stream.Length1 = len(t1.clear)
    stream.Length2 = len(enc)
    stream.Length3 = len(t1.trailer)
    return bytes(enc)


# ---------------------------------------------------------------- one font


def _program(fd: pikepdf.Dictionary) -> tuple[str, set[str], dict[int, str]]:
    """(kind, glyph names in the program, the program's own encoding)."""
    ff = fd.get("/FontFile")
    if isinstance(ff, pikepdf.Stream):
        t1 = _type1(ff)
        enc = {int(c): n.decode("latin-1") for c, n in _DUP.findall(t1.clear)}
        if b"StandardEncoding" in t1.clear and not enc:
            enc = dict(BASE_ENCODINGS["/StandardEncoding"])
        return "type1", set(t1.names), enc
    ff3 = fd.get("/FontFile3")
    if isinstance(ff3, pikepdf.Stream) and str(ff3.get("/Subtype", "")) == "/Type1C":
        cff = CFFFontSet()
        cff.decompile(io.BytesIO(ff3.read_bytes()), None)
        top = cff[cff.fontNames[0]]
        raw = getattr(top, "Encoding", "StandardEncoding")
        if isinstance(raw, str):
            enc = dict(BASE_ENCODINGS["/StandardEncoding"]) if raw == "StandardEncoding" else {}
        else:
            enc = {i: n for i, n in enumerate(raw) if n and n != ".notdef"}
        return "cff", set(top.CharStrings.keys()), enc
    if "/FontFile2" in fd:
        raise _Unsupported("it is a TrueType font, which finds letters by number")
    raise _Unsupported("its embedded program is not Type 1 or CFF")


def _missing(font: pikepdf.Dictionary, codes: set[int]) -> tuple[str, dict[str, float]]:
    """(program kind, missing glyph name -> stated width) for the codes the pages draw.

    Glyph names come from the font dictionary's encoding, or for a symbolic font without one
    from the program's own encoding, as ISO 32000-1 9.6.6 says. A code the encoding leaves
    out draws .notdef, which every program has."""
    fd = font.get("/FontDescriptor")
    if not isinstance(fd, pikepdf.Dictionary):
        return "", {}
    kind, have, own = _program(fd)
    names = code_names(font)
    if names is None:
        names = dict(own)
        enc = font.get("/Encoding")
        if isinstance(enc, pikepdf.Dictionary):
            code = 0
            for item in enc.get("/Differences", pikepdf.Array()):
                if isinstance(item, int):
                    code = int(item)
                elif isinstance(item, pikepdf.Name):
                    names[code] = str(item)[1:]
                    code += 1
    out: dict[str, float] = {}
    for code in sorted(codes):
        name = names.get(code)
        if name is not None and name not in have and name != ".notdef":
            out[name] = _stated_width(font, code)
    return kind, out


def _charset(fd: pikepdf.Dictionary, names: list[str]) -> None:
    cs = fd.get("/CharSet")
    if not isinstance(cs, pikepdf.String):
        return
    text = str(cs)
    for n in names:
        if f"/{n}" not in re.findall(r"/[^\s/]+", text):
            text += f"/{n}"
    fd.CharSet = pikepdf.String(text)


def add_missing_glyphs(src: Path, dst: Path, check: bool = True) -> GlyphReport:
    """Add empty glyphs for letters the embedded program lacks; see the module docstring."""
    report = GlyphReport()
    with pikepdf.open(src) as pdf:
        for objgen, use in sorted(font_uses(pdf).items()):
            font = pdf.get_object(objgen)
            if not isinstance(font, pikepdf.Dictionary) or not use.codes:
                continue
            if str(font.get("/Subtype", "")) not in ("/Type1", "/MMType1"):
                continue
            fd = font.get("/FontDescriptor")
            if not isinstance(fd, pikepdf.Dictionary) or not any(
                k in fd for k in ("/FontFile", "/FontFile2", "/FontFile3")
            ):
                continue
            label = re.sub(r"^[A-Z]{6}\+", "", str(font.get("/BaseFont", "unnamed")).lstrip("/"))
            fix = GlyphFix(label, f"{objgen[0]} {objgen[1]}", sorted(use.pages))
            try:
                kind, missing = _missing(font, use.codes)
                if not missing:
                    continue
                fix.glyphs = sorted(missing)
                if kind == "cff":
                    ff3 = fd.FontFile3
                    ff3.write(_cff_add(ff3.read_bytes(), missing))
                else:
                    _t1_add(cast(pikepdf.Stream, fd.FontFile), missing)
                _charset(fd, fix.glyphs)
            except _Unsupported as exc:
                if fix.glyphs:
                    fix.reason = str(exc)
                    report.left.append(fix)
                continue
            except Exception as exc:  # a program fontTools can't read: leave it alone
                log.info("font %s: %s", label, type(exc).__name__)
                if fix.glyphs:
                    fix.reason = "its embedded program could not be read"
                    report.left.append(fix)
                continue
            report.fixed.append(fix)
        pdf.save(dst)
    if check and report.fixed:
        from a11y_engine.structure.verify import visual_diff

        changed = visual_diff(src, dst) or visual_diff(src, dst, scale=2.0)
        if changed:
            # Something drew differently: keep the file as it was.
            dst.write_bytes(src.read_bytes())
            pages = ", ".join(str(p) for p in changed[:5])
            for d in report.fixed:
                d.reason = f"adding the letters changed how page {pages} looks"
            report.left += report.fixed
            report.fixed = []
    return report
