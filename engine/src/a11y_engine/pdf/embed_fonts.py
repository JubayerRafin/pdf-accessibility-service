"""Embed free fonts with the same letter widths in place of fonts the file does not carry.

veraPDF rule 7.21.4.1-1 (PDF/UA-1, ISO 32000-1 9.9) fails when a font used on a page is not
embedded. Most such fonts are the standard ones (Times, Helvetica, Courier) or Word's
defaults (Times New Roman, Arial, Courier New, Calibri, Cambria), and free fonts exist that
were drawn to the same letter widths: Liberation Sans, Serif and Mono (SIL Open Font
License), Carlito (OFL) and Caladea (Apache 2.0). See docs/decisions/0011-embed-free-fonts.md.

Rules, so that no text moves and nothing else changes:
- Only simple fonts (one byte per letter). Composite fonts address glyphs by number in a font
  we do not have, so they are left alone.
- Only families with a known same-width free font, matched by name.
- Every letter the file actually draws with the font must exist in the free font and have
  the same width (within 1/1000 of the font size, veraPDF's own tolerance) as the width the
  file states. The file's widths are kept, so the position of every letter stays the same.
- The content streams are not touched; only the font dictionary changes and the font
  program (a subset holding just the letters used) is added.
- The caller renders the changed pages before and after (`glyph_shape_check`) and undoes the
  swap for any font whose pages show more than letter-shape differences.

Everything else is reported with a reason, for the review console.
"""

from __future__ import annotations

import hashlib
import io
import logging
import os
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import pikepdf
from fontTools import subset as ft_subset
from fontTools.agl import AGL2UV, UV2AGL, toUnicode
from fontTools.ttLib import TTFont
from pdfminer.fontmetrics import FONT_METRICS
from pdfminer.latin_enc import ENCODING as LATIN_ENCODING

log = logging.getLogger(__name__)
logging.getLogger("fontTools").setLevel(logging.ERROR)

# Free fonts drawn to the same widths as the fonts on the left. Files come from the system
# (Debian/Ubuntu packages fonts-liberation2, fonts-crosextra-carlito, fonts-crosextra-caladea,
# fonts-urw-base35), from A11Y_FONT_DIRS, or ship with the engine (Gelasio). Each style:
# regular, bold, italic, bold italic.
SUBSTITUTES: dict[str, tuple[str, str, str, str]] = {
    "sans": (
        "LiberationSans-Regular",
        "LiberationSans-Bold",
        "LiberationSans-Italic",
        "LiberationSans-BoldItalic",
    ),
    "serif": (
        "LiberationSerif-Regular",
        "LiberationSerif-Bold",
        "LiberationSerif-Italic",
        "LiberationSerif-BoldItalic",
    ),
    "mono": (
        "LiberationMono-Regular",
        "LiberationMono-Bold",
        "LiberationMono-Italic",
        "LiberationMono-BoldItalic",
    ),
    "calibri": ("Carlito-Regular", "Carlito-Bold", "Carlito-Italic", "Carlito-BoldItalic"),
    "cambria": ("Caladea-Regular", "Caladea-Bold", "Caladea-Italic", "Caladea-BoldItalic"),
    # Gelasio (OFL) is drawn to Georgia's widths; it ships with the engine (a11y_engine/fonts).
    "georgia": ("Gelasio-Regular", "Gelasio-Bold", "Gelasio-Italic", "Gelasio-BoldItalic"),
}
# Second choices, tried when the first has a letter of another width or whose letters look
# different: URW's fonts drawn to Adobe's Times, Helvetica and Courier widths (package
# fonts-urw-base35, AGPL with the font exception), for example Times-Roman's µ, which is
# narrower than in Liberation Serif, or Helvetica-Oblique, whose slanted letters Liberation
# Sans Italic draws in Arial's italic shapes. They are CFF fonts and are embedded as such.
ALTERNATES: dict[str, tuple[str, str, str, str]] = {
    "sans": ("NimbusSans-Regular", "NimbusSans-Bold", "NimbusSans-Italic", "NimbusSans-BoldItalic"),
    "serif": (
        "NimbusRoman-Regular",
        "NimbusRoman-Bold",
        "NimbusRoman-Italic",
        "NimbusRoman-BoldItalic",
    ),
    "mono": (
        "NimbusMonoPS-Regular",
        "NimbusMonoPS-Bold",
        "NimbusMonoPS-Italic",
        "NimbusMonoPS-BoldItalic",
    ),
}
# Family names (lower case, no spaces, PostScript suffixes PS/MT removed) and their free
# font. Exact names only: "Arial Narrow" or "Helvetica Neue" have other widths.
FAMILIES: dict[str, str] = {
    "helvetica": "sans",
    "arial": "sans",
    "times": "serif",
    "timesroman": "serif",
    "timesnewroman": "serif",
    "courier": "mono",
    "couriernew": "mono",
    "calibri": "calibri",
    "cambria": "cambria",
    "georgia": "georgia",
}
WIDTH_TOLERANCE = 1.0  # in 1/1000 of the font size, as veraPDF 7.21.5-1
_SIMPLE = {"/Type1", "/MMType1", "/TrueType"}
_TEXT_OPS = {"Tj", "TJ", "'", '"'}

_STD: dict[int, str] = {}
_WIN: dict[int, str] = {}
_MAC: dict[int, str] = {}
_PDFDOC: dict[int, str] = {}
for _name, _std, _mac, _win, _pdf in LATIN_ENCODING:
    for _table, _code in ((_STD, _std), (_MAC, _mac), (_WIN, _win), (_PDFDOC, _pdf)):
        if _code is not None:
            _table.setdefault(_code, _name)
# WinAnsi draws these codes with the glyphs below even though latin_enc leaves them out.
_WIN.setdefault(0xA0, "space")
_WIN.setdefault(0xAD, "hyphen")
BASE_ENCODINGS = {
    "/StandardEncoding": _STD,
    "/WinAnsiEncoding": _WIN,
    "/MacRomanEncoding": _MAC,
    "/PDFDocEncoding": _PDFDOC,
}


@dataclass
class FontDecision:
    font: str  # the font's name in the file
    object: str  # "12 0" style reference
    pages: list[int]  # 1-based pages that draw with it
    embedded_as: str = ""  # the free font's name, when embedded
    base_font: str = ""  # the new /BaseFont (subset tag + name), when embedded
    reason: str = ""  # why it was left alone (empty when embedded)
    letters: int = 0  # distinct letters drawn
    stem: str = ""  # the free font's file name, when embedded

    def as_dict(self) -> dict[str, Any]:
        return {
            "font": self.font,
            "object": self.object,
            "pages": self.pages,
            "embedded_as": self.embedded_as,
            "base_font": self.base_font,
            "reason": self.reason,
            "letters": self.letters,
        }


@dataclass
class EmbedReport:
    embedded: list[FontDecision] = field(default_factory=list)
    left: list[FontDecision] = field(default_factory=list)  # not embedded, with the reason
    undone: list[FontDecision] = field(default_factory=list)  # embedded, then undone
    check: dict[str, Any] = field(default_factory=dict)  # the letter check's summary

    @property
    def changed(self) -> bool:
        return bool(self.embedded)

    def undo_all(self, reason: str) -> None:
        """Record that the embedded fonts were taken out again (the caller keeps the file
        from before embedding)."""
        for d in self.embedded:
            d.reason = reason
            d.embedded_as = d.base_font = ""
        self.undone += self.embedded
        self.embedded = []

    def font_names(self) -> set[str]:
        """Names a renderer may report for the embedded fonts (with and without the tag)."""
        return {d.base_font for d in self.embedded} | {d.embedded_as for d in self.embedded}

    def pages_changed(self) -> list[int]:
        return sorted({p for d in self.embedded for p in d.pages})

    def open_items(self) -> list[str]:
        """Plain-language notes for the reviewer; they do not block approval."""
        out: list[str] = []
        for d in self.left + self.undone:
            pages = ", ".join(str(p) for p in d.pages[:8]) + ("..." if len(d.pages) > 8 else "")
            out.append(
                f"Font {d.font} (page {pages}) is not embedded: {d.reason}. Export the source "
                "file again with fonts embedded, or veraPDF will keep reporting rule 7.21.4.1-1."
            )
        return out

    def as_dict(self) -> dict[str, Any]:
        return {
            "embedded": [d.as_dict() for d in self.embedded],
            "left": [d.as_dict() for d in self.left],
            "undone": [d.as_dict() for d in self.undone],
            "check": self.check,
        }


# ---------------------------------------------------------------- font files


BUNDLED_FONTS = Path(__file__).resolve().parent.parent / "fonts"  # fonts the engine ships


def font_dirs() -> list[Path]:
    env = os.environ.get("A11Y_FONT_DIRS", "")
    dirs = [Path(p) for p in env.split(os.pathsep) if p]
    return [BUNDLED_FONTS, *(dirs or [Path("/usr/share/fonts"), Path("/usr/local/share/fonts")])]


@lru_cache(maxsize=8)
def _find_files(dirs: tuple[Path, ...]) -> dict[str, Path]:
    wanted = {
        stem for table in (SUBSTITUTES, ALTERNATES) for styles in table.values() for stem in styles
    }
    found: dict[str, Path] = {}
    for root in dirs:
        if not root.is_dir():
            continue
        for path in sorted([*root.rglob("*.ttf"), *root.rglob("*.otf")]):
            if path.stem in wanted and path.stem not in found:
                found[path.stem] = path
    return found


def candidates(family: str, style: int) -> list[str]:
    """Free fonts to try for a family and style, best first."""
    out = [SUBSTITUTES[family][style]]
    if family in ALTERNATES:
        out.append(ALTERNATES[family][style])
    return out


def available_fonts() -> dict[str, Path]:
    return _find_files(tuple(font_dirs()))


@dataclass
class _Program:
    path: Path
    name: str  # PostScript name
    upm: int
    cmap: dict[int, str]
    advance: dict[str, int]
    bbox: tuple[int, int, int, int]
    italic_angle: float
    ascent: int
    descent: int
    cap_height: int
    weight: int
    fixed: bool
    fs_type: int  # OS/2 embedding permissions: 0 installable; 0x2 restricted; 0x100 no subsets
    cff: bool = False  # PostScript outlines (OpenType CFF): embedded as a Type 1 (CFF) font

    def width(self, glyph: str) -> float:
        return self.advance[glyph] * 1000.0 / self.upm


@lru_cache(maxsize=32)
def _program(path: Path) -> _Program:
    tt = TTFont(str(path), lazy=True)
    try:
        upm = int(tt["head"].unitsPerEm)
        head = tt["head"]
        os2 = tt["OS/2"]
        cap = int(getattr(os2, "sCapHeight", 0) or 0) or int(tt["hhea"].ascent * 0.7)
        return _Program(
            path=path,
            name=str(tt["name"].getDebugName(6) or path.stem),
            upm=upm,
            cmap=dict(tt.getBestCmap() or {}),
            advance={g: int(m[0]) for g, m in tt["hmtx"].metrics.items()},
            bbox=(int(head.xMin), int(head.yMin), int(head.xMax), int(head.yMax)),
            italic_angle=float(tt["post"].italicAngle),
            ascent=int(tt["hhea"].ascent),
            descent=int(tt["hhea"].descent),
            cap_height=cap,
            weight=int(os2.usWeightClass),
            fixed=bool(tt["post"].isFixedPitch),
            fs_type=int(os2.fsType),
            cff="CFF " in tt,
        )
    finally:
        tt.close()


# ---------------------------------------------------------------- names


def _clean_name(base: str) -> str:
    name = base.lstrip("/")
    return re.sub(r"^[A-Z]{6}\+", "", name)


def substitute_for(base_font: str) -> tuple[str, int] | None:
    """(family key, style index) for a font name, or None when no same-width font is known.

    Style index: 0 regular, 1 bold, 2 italic, 3 bold italic.
    """
    name = _clean_name(base_font)
    m = re.match(r"^([^,-]*)[,-]?(.*)$", name)
    family, style = (m.group(1), m.group(2)) if m else (name, "")
    key = re.sub(r"[\s_]", "", family).lower()
    key = re.sub(r"(psmt|mt|ps)$", "", key)
    # "Arial-BoldMT" and "Times-Roman" keep the style after the separator; Word writes
    # "Arial,Bold"; some producers glue it on ("ArialBold", "TimesNewRomanBoldItalic").
    glued = re.match(r"^(.*?)(bolditalic|boldoblique|bold|italic|oblique)$", key)
    style_text = style.lower()
    if key not in FAMILIES and glued and glued.group(1) in FAMILIES:
        key, style_text = glued.group(1), glued.group(2) + style_text
    sub = FAMILIES.get(key)
    if sub is None:
        return None
    bold = "bold" in style_text
    italic = "italic" in style_text or "oblique" in style_text
    rest = re.sub(r"bold|italic|oblique|roman|regular|book|normal|mt|ps|[\s,-]", "", style_text)
    if rest:  # "Arial-Black", "Times-Semibold", "Courier-Light": other widths
        return None
    return sub, (1 if bold else 0) + (2 if italic else 0)


# ---------------------------------------------------------------- what the file draws


@dataclass
class _Use:
    codes: set[int] = field(default_factory=set)
    pages: set[int] = field(default_factory=set)


def _fonts_in(resources: Any) -> dict[str, pikepdf.Dictionary]:
    if not isinstance(resources, pikepdf.Dictionary):
        return {}
    fonts = resources.get("/Font")
    if not isinstance(fonts, pikepdf.Dictionary):
        return {}
    return {str(k): v for k, v in fonts.items() if isinstance(v, pikepdf.Dictionary)}


def _strings(op: str, operands: list[Any]) -> Iterator[bytes]:
    if op == "TJ" and operands and isinstance(operands[0], pikepdf.Array):
        for item in operands[0]:
            if isinstance(item, pikepdf.String):
                yield bytes(item)
    elif operands and isinstance(operands[-1], pikepdf.String):
        yield bytes(operands[-1])


def _walk(
    stream: Any,
    resources: Any,
    page: int,
    uses: dict[tuple[int, int], _Use],
    seen: set[Any],
    depth: int = 0,
    current: pikepdf.Dictionary | None = None,
) -> None:
    if depth > 12:
        return
    fonts = _fonts_in(resources)
    xobjects = resources.get("/XObject") if isinstance(resources, pikepdf.Dictionary) else None
    states = resources.get("/ExtGState") if isinstance(resources, pikepdf.Dictionary) else None
    stack: list[pikepdf.Dictionary | None] = []  # the font is part of the graphics state
    try:
        ops = pikepdf.parse_content_stream(stream)
    except Exception:  # damaged stream: nothing to learn from it
        return
    for item in ops:
        if isinstance(item, pikepdf.ContentStreamInlineImage):
            continue
        op = str(item.operator)
        if op == "q":
            stack.append(current)
        elif op == "Q":
            current = stack.pop() if stack else current
        elif op == "Tf" and item.operands:
            current = fonts.get(str(item.operands[0]))
        elif op == "gs" and item.operands and isinstance(states, pikepdf.Dictionary):
            gs = states.get(str(item.operands[0]))
            spec = gs.get("/Font") if isinstance(gs, pikepdf.Dictionary) else None
            first = spec[0] if isinstance(spec, pikepdf.Array) and len(spec) else None
            if isinstance(first, pikepdf.Dictionary):
                current = first
        elif op in _TEXT_OPS and current is not None and current.is_indirect:
            use = uses.setdefault(current.objgen, _Use())
            use.pages.add(page)
            for s in _strings(op, list(item.operands)):
                use.codes.update(s)
        elif op == "Do" and item.operands and isinstance(xobjects, pikepdf.Dictionary):
            xo = xobjects.get(str(item.operands[0]))
            if not isinstance(xo, pikepdf.Stream) or str(xo.get("/Subtype", "")) != "/Form":
                continue
            key = (
                xo.objgen if xo.is_indirect else id(xo),
                page,
                current.objgen if current is not None and current.is_indirect else None,
            )
            if key in seen:
                continue
            seen.add(key)
            # A form starts with the caller's graphics state, font included.
            _walk(xo, xo.get("/Resources", resources), page, uses, seen, depth + 1, current)


def _annotation_streams(page: pikepdf.Page) -> Iterator[pikepdf.Stream]:
    for annot in page.obj.get("/Annots", pikepdf.Array()):
        ap = annot.get("/AP") if isinstance(annot, pikepdf.Dictionary) else None
        if not isinstance(ap, pikepdf.Dictionary):
            continue
        for state in ap.values():
            if isinstance(state, pikepdf.Stream):
                yield state
            elif isinstance(state, pikepdf.Dictionary):
                yield from (v for v in state.values() if isinstance(v, pikepdf.Stream))


def _form_default_fonts(pdf: pikepdf.Pdf) -> tuple[set[tuple[int, int]], set[tuple[int, int]]]:
    """Fonts in the form's default resources (/DR), which viewers use to draw what a person
    types into a field, and the dictionaries that hold them. They stay exactly as they are,
    so typing works as before."""
    out: set[tuple[int, int]] = set()
    holders_seen: set[tuple[int, int]] = set()
    form = pdf.Root.get("/AcroForm")
    holders = [form] if isinstance(form, pikepdf.Dictionary) else []
    fields = form.get("/Fields") if isinstance(form, pikepdf.Dictionary) else None
    stack = list(fields) if isinstance(fields, pikepdf.Array) else []
    seen: set[Any] = set()
    while stack and len(seen) < 20000:
        f = stack.pop()
        if not isinstance(f, pikepdf.Dictionary) or (f.is_indirect and f.objgen in seen):
            continue
        if f.is_indirect:
            seen.add(f.objgen)
        holders.append(f)
        kids = f.get("/Kids")
        if isinstance(kids, pikepdf.Array):
            stack.extend(kids)
    for h in holders:
        dr = h.get("/DR")
        fonts = dr.get("/Font") if isinstance(dr, pikepdf.Dictionary) else None
        for d in (dr, fonts):
            if isinstance(d, pikepdf.Dictionary) and d.is_indirect:
                holders_seen.add(d.objgen)
        if isinstance(fonts, pikepdf.Dictionary):
            out.update(v.objgen for v in fonts.values() if v.is_indirect)
    return out, holders_seen


def _separate_fonts(pdf: pikepdf.Pdf) -> int:
    """Give each font the pages and appearances draw with an object of its own where needed.

    Fonts written straight into a resource dictionary (often an empty form field's appearance)
    get an object, so they can be found and embedded like any other; identical ones share
    one. Fonts that are also the form's default fonts get a copy, so embedding never touches
    the fonts used for typing. Nothing on the page changes."""
    shared: dict[bytes, pikepdf.Object] = {}
    copies: dict[tuple[int, int], pikepdf.Object] = {}
    defaults, default_dicts = _form_default_fonts(pdf)
    seen: set[Any] = set()
    moved = 0

    def own(font: pikepdf.Dictionary) -> pikepdf.Object:
        return pdf.make_indirect(pikepdf.Dictionary({str(k): v for k, v in font.items()}))

    def visit(resources: Any, depth: int) -> None:
        nonlocal moved
        if depth > 12 or not isinstance(resources, pikepdf.Dictionary):
            return
        key = resources.objgen if resources.is_indirect else id(resources)
        if key in seen or key in default_dicts:
            return
        seen.add(key)
        fonts = resources.get("/Font")
        if (
            isinstance(fonts, pikepdf.Dictionary)
            and fonts.is_indirect
            and fonts.objgen in default_dicts
        ):  # shared with /DR: work on a copy of the list
            resources.Font = pikepdf.Dictionary({str(k): v for k, v in fonts.items()})
            fonts = resources.Font
        if isinstance(fonts, pikepdf.Dictionary):
            for name, font in list(fonts.items()):
                if (
                    not isinstance(font, pikepdf.Dictionary)
                    or str(font.get("/Subtype", "")) not in _SIMPLE
                    or _is_embedded(font)
                ):
                    continue
                if not font.is_indirect:
                    raw = bytes(font.unparse())
                    if raw not in shared:
                        shared[raw] = own(font)
                    fonts[name] = shared[raw]
                    moved += 1
                elif font.objgen in defaults:
                    if font.objgen not in copies:
                        copies[font.objgen] = own(font)
                    fonts[name] = copies[font.objgen]
                    moved += 1
        xobjects = resources.get("/XObject")
        if isinstance(xobjects, pikepdf.Dictionary):
            for xo in xobjects.values():
                if isinstance(xo, pikepdf.Stream) and str(xo.get("/Subtype", "")) == "/Form":
                    visit(xo.get("/Resources"), depth + 1)

    for page in pdf.pages:
        visit(page.obj.get("/Resources"), 0)
        for st in _annotation_streams(page):
            visit(st.get("/Resources"), 0)
    return moved


def font_uses(pdf: pikepdf.Pdf) -> dict[tuple[int, int], _Use]:
    """Letters drawn with each font (by object number) and the pages, forms and annotations
    that draw them."""
    uses: dict[tuple[int, int], _Use] = {}
    seen: set[Any] = set()
    for i, page in enumerate(pdf.pages):
        res = page.obj.get("/Resources")
        _walk(page, res, i + 1, uses, seen)
        for st in _annotation_streams(page):
            _walk(st, st.get("/Resources"), i + 1, uses, seen)
    return uses


# ---------------------------------------------------------------- one font


def _is_embedded(font: pikepdf.Dictionary) -> bool:
    if str(font.get("/Subtype", "")) == "/Type0":
        kids = font.get("/DescendantFonts")
        if not isinstance(kids, pikepdf.Array) or not len(kids):
            return False
        kid = kids[0]
        if not isinstance(kid, pikepdf.Dictionary):
            return False
        font = kid
    fd = font.get("/FontDescriptor")
    return isinstance(fd, pikepdf.Dictionary) and any(
        k in fd for k in ("/FontFile", "/FontFile2", "/FontFile3")
    )


def code_names(font: pikepdf.Dictionary) -> dict[int, str] | None:
    """Code to glyph name, from the font's encoding. None when the encoding is built into a
    program we do not have (symbolic fonts)."""
    enc = font.get("/Encoding")
    fd = font.get("/FontDescriptor")
    flags = int(fd.get("/Flags", 0)) if isinstance(fd, pikepdf.Dictionary) else 0
    base: dict[int, str]
    if isinstance(enc, pikepdf.Name):
        if str(enc) not in BASE_ENCODINGS:
            return None
        return dict(BASE_ENCODINGS[str(enc)])
    if isinstance(enc, pikepdf.Dictionary):
        be = enc.get("/BaseEncoding")
        if isinstance(be, pikepdf.Name):
            if str(be) not in BASE_ENCODINGS:
                return None
            base = dict(BASE_ENCODINGS[str(be)])
        elif flags & 4 and not flags & 32:
            return None  # symbolic: the base is the font program's own encoding
        else:
            base = dict(_STD)
        code = 0
        for item in enc.get("/Differences", pikepdf.Array()):
            if isinstance(item, int):
                code = int(item)
            elif isinstance(item, pikepdf.Name):
                base[code] = str(item)[1:]
                code += 1
        return base
    if flags & 4 and not flags & 32:
        return None
    return dict(_STD)  # no encoding: StandardEncoding for a non-symbolic font


def _unicode(glyph: str) -> int | None:
    text = toUnicode(glyph)
    if len(text) != 1:
        return None
    return ord(text)


def _afm_widths(base_font: str) -> dict[str, float] | None:
    metrics = FONT_METRICS.get(_clean_name(base_font))
    if metrics is None:
        return None
    by_char: dict[str, int] = metrics[1]
    out: dict[str, float] = {}
    for char, w in by_char.items():
        if len(char) == 1 and ord(char) in UV2AGL:
            out[UV2AGL[ord(char)]] = float(w)
    return out


def _stated_width(
    font: pikepdf.Dictionary, code: int, glyph: str, afm: dict[str, float] | None
) -> float | None:
    widths = font.get("/Widths")
    if isinstance(widths, pikepdf.Array):
        first = int(font.get("/FirstChar", 0))
        if first <= code < first + len(widths):
            return float(widths[code - first])
        fd = font.get("/FontDescriptor")
        return float(fd.get("/MissingWidth", 0)) if isinstance(fd, pikepdf.Dictionary) else 0.0
    if afm is not None:
        return afm.get(glyph)
    return None


@dataclass
class _Plan:
    font: pikepdf.Dictionary
    program: _Program
    names: dict[int, str]  # used code -> glyph name
    unicodes: dict[int, int]  # used code -> Unicode the free font maps to the glyph
    afm: dict[str, float] | None
    stem: str = ""  # the free font's file name, without the extension


def plan_font(
    font: pikepdf.Dictionary,
    codes: set[int],
    files: dict[str, Path],
    avoid: set[str] | frozenset[str] = frozenset(),
) -> tuple[_Plan | None, str]:
    """Decide whether one font can take a same-width free font. Returns (plan, reason).

    The free fonts for its family are tried in order (`avoid` names ones already put back by
    the letter check); the reason, when none fits, is the first one's."""
    base = str(font.get("/BaseFont", ""))
    subtype = str(font.get("/Subtype", ""))
    if subtype not in _SIMPLE:
        what = "a composite font" if subtype == "/Type0" else f"a {subtype[1:]} font"
        return None, f"it is {what}, which addresses letters by number in the original font"
    choice = substitute_for(base)
    if choice is None:
        return None, "no free font with the same letter widths is known for it"
    names = code_names(font)
    if names is None:
        return None, "its letters are chosen by the original font program (symbol font)"
    afm = None if isinstance(font.get("/Widths"), pikepdf.Array) else _afm_widths(base)
    if afm is None and not isinstance(font.get("/Widths"), pikepdf.Array):
        return None, "the file states no letter widths for it"
    reasons: list[str] = []
    for stem in candidates(*choice):
        if stem in avoid:
            continue
        path = files.get(stem)
        if path is None:
            if not reasons:
                reasons.append(f"the free font {stem} is not installed on the server")
            continue
        plan, reason = _plan_with(font, codes, _program(path), names, afm, stem)
        if plan is not None:
            return plan, ""
        reasons.append(reason)
    return None, "; ".join(reasons) if reasons else "every free font for it looked different"


def _plan_with(
    font: pikepdf.Dictionary,
    codes: set[int],
    program: _Program,
    names: dict[int, str],
    afm: dict[str, float] | None,
    stem: str,
) -> tuple[_Plan | None, str]:
    if program.fs_type & 0x0302:  # restricted, or no subsetting / bitmap only
        return None, f"the license flags in {stem} do not allow embedding a subset"
    used: dict[int, str] = {}
    unicodes: dict[int, int] = {}
    for code in sorted(codes):
        glyph = names.get(code)
        if glyph is None or glyph == ".notdef":
            return None, f"code {code} has no letter in its encoding"
        uv = _unicode(glyph)
        gname = program.cmap.get(uv) if uv is not None else None
        if uv is None or gname is None or gname == ".notdef":
            return None, f"the free font has no '{glyph}' letter"
        stated = _stated_width(font, code, glyph, afm)
        if stated is None:
            return None, f"the width of '{glyph}' is not known"
        actual = program.width(gname)
        if abs(actual - stated) > WIDTH_TOLERANCE:
            return None, (
                f"'{glyph}' is {stated:g} wide in the file and {actual:.0f} in {program.name}"
            )
        used[code] = glyph
        unicodes[code] = uv
    return _Plan(font, program, used, unicodes, afm, stem), ""


def _subset(plan: _Plan) -> bytes:
    opts = ft_subset.Options()
    opts.name_IDs = ["*"]
    opts.name_languages = ["*"]
    # An empty .notdef: a letter missing from the subset would draw nothing, which the letter
    # check sees, rather than a box. The planning step already refuses missing letters.
    opts.notdef_outline = False
    opts.recalc_bounds = False
    opts.layout_features = []
    opts.drop_tables += ["GSUB", "GPOS", "GDEF", "BASE", "JSTF", "DSIG", "kern", "morx"]
    opts.glyph_names = True
    tt = TTFont(str(plan.program.path))
    try:
        sub = ft_subset.Subsetter(opts)
        sub.populate(unicodes=sorted(set(plan.unicodes.values())))
        sub.subset(tt)
        buf = io.BytesIO()
        tt.save(buf)
        return buf.getvalue()
    finally:
        tt.close()


def _tag(plan: _Plan) -> str:
    digest = hashlib.sha256(
        (plan.program.name + ",".join(map(str, sorted(plan.names)))).encode()
    ).digest()
    return "".join(chr(ord("A") + b % 26) for b in digest[:6])


def _encoding(plan: _Plan) -> pikepdf.Object:
    """WinAnsi plus the differences the used codes need: TrueType fonts may only name
    MacRoman or WinAnsi as their base, with Adobe Glyph List names (veraPDF 7.21.6)."""
    enc = plan.font.get("/Encoding")
    if isinstance(enc, pikepdf.Name) and str(enc) in ("/WinAnsiEncoding", "/MacRomanEncoding"):
        return enc
    diffs: list[Any] = []
    last = -2
    for code in sorted(plan.names):
        glyph = plan.names[code]
        if _WIN.get(code) == glyph:
            continue
        if glyph not in AGL2UV:
            glyph = UV2AGL.get(plan.unicodes[code], glyph)
        if code != last + 1:
            diffs.append(code)
        diffs.append(pikepdf.Name("/" + glyph))
        last = code
    if not diffs:
        return pikepdf.Name.WinAnsiEncoding
    return pikepdf.Dictionary(
        Type=pikepdf.Name.Encoding,
        BaseEncoding=pikepdf.Name.WinAnsiEncoding,
        Differences=pikepdf.Array(diffs),
    )


def _cff_encoding(plan: _Plan) -> pikepdf.Object:
    """Every used code named after the free font's own glyph, so the program's names (not
    the Adobe Glyph List) decide which letter is drawn."""
    diffs: list[Any] = []
    last = -2
    for code in sorted(plan.names):
        uv = plan.unicodes.get(code)
        glyph = plan.program.cmap.get(uv) if uv is not None else None
        if glyph is None:
            continue  # draws .notdef (nothing); the letter check sees the missing letter
        if code != last + 1:
            diffs.append(code)
        diffs.append(pikepdf.Name("/" + glyph))
        last = code
    return pikepdf.Dictionary(
        Type=pikepdf.Name.Encoding,
        BaseEncoding=pikepdf.Name.WinAnsiEncoding,
        Differences=pikepdf.Array(diffs),
    )


def _apply(pdf: pikepdf.Pdf, plan: _Plan) -> tuple[str, str]:
    font, prog = plan.font, plan.program
    data = _subset(plan)
    name = f"{_tag(plan)}+{prog.name}"
    scale = 1000.0 / prog.upm

    old_fd = font.get("/FontDescriptor")
    fd = pikepdf.Dictionary()
    if isinstance(old_fd, pikepdf.Dictionary):
        for k, v in old_fd.items():
            if k not in ("/FontFile", "/FontFile2", "/FontFile3", "/CharSet", "/CIDSet"):
                fd[k] = v
    flags = int(fd.get("/Flags", 0))
    flags = (flags & ~4) | 32  # non-symbolic: letters are found by name through the encoding
    if prog.fixed:
        flags |= 1
    if prog.italic_angle:
        flags |= 64
    fd.Type = pikepdf.Name.FontDescriptor
    fd.FontName = pikepdf.Name("/" + name)
    fd.Flags = flags
    for key, value in (
        ("/FontBBox", pikepdf.Array([round(v * scale) for v in prog.bbox])),
        ("/ItalicAngle", prog.italic_angle),
        ("/Ascent", round(prog.ascent * scale)),
        ("/Descent", round(prog.descent * scale)),
        ("/CapHeight", round(prog.cap_height * scale)),
        ("/StemV", 140 if prog.weight >= 600 else 80),
    ):
        if key not in fd:
            fd[key] = value
    if prog.cff:
        # PostScript outlines: the bare CFF program as a Type 1 font (FontFile3 /Type1C),
        # whose letters the encoding picks by glyph name.
        tt = TTFont(io.BytesIO(data))
        try:
            cff = tt["CFF "].compile(tt)
        finally:
            tt.close()
        stream = pdf.make_stream(cff)
        stream.Subtype = pikepdf.Name.Type1C
        fd.FontFile3 = stream
    else:
        stream = pdf.make_stream(data)
        stream.Length1 = len(data)
        fd.FontFile2 = stream

    if not isinstance(font.get("/Widths"), pikepdf.Array):
        # A standard font without widths: write the standard widths it was drawn with.
        afm = plan.afm or {}
        first, last = min(plan.names), max(plan.names)
        names = code_names(font) or {}
        font.FirstChar = first
        font.LastChar = last
        font.Widths = pikepdf.Array(
            [round(afm.get(names.get(c, ""), 0.0)) for c in range(first, last + 1)]
        )
    font.Encoding = _cff_encoding(plan) if prog.cff else _encoding(plan)
    font.Subtype = pikepdf.Name.Type1 if prog.cff else pikepdf.Name.TrueType
    font.BaseFont = pikepdf.Name("/" + name)
    font.FontDescriptor = pdf.make_indirect(fd)
    return prog.name, name


def _label(font: pikepdf.Dictionary) -> str:
    return _clean_name(str(font.get("/BaseFont", "unnamed")))


def embed_fonts(
    src: Path,
    dst: Path,
    skip: dict[str, str] | None = None,
    avoid: dict[str, set[str]] | None = None,
    put_back: dict[str, str] | None = None,
) -> EmbedReport:
    """Embed same-width free fonts for the non-embedded simple fonts the file draws with.

    `skip` maps object references ("12 0") to leave alone to the reason, for example a
    render check that found more than letter-shape differences on their pages.
    """
    skip = skip or {}
    avoid = avoid or {}
    report = EmbedReport()
    files = available_fonts()
    with pikepdf.open(src) as pdf:
        _separate_fonts(pdf)
        uses = font_uses(pdf)
        for objgen, use in sorted(uses.items()):
            font = pdf.get_object(objgen)
            if not isinstance(font, pikepdf.Dictionary):
                continue
            if str(font.get("/Subtype", "")) == "/Type3" or _is_embedded(font):
                continue
            ref = f"{objgen[0]} {objgen[1]}"
            decision = FontDecision(
                font=_label(font), object=ref, pages=sorted(use.pages), letters=len(use.codes)
            )
            if ref in skip:
                decision.reason = skip[ref]
                report.undone.append(decision)
                continue
            if str(font.get("/Subtype", "")) == "/Type0":
                # Composite fonts are checked by object, not by what they draw.
                decision.reason = (
                    "it is a composite font, which addresses letters by number in the original font"
                )
                report.left.append(decision)
                continue
            if use.codes:
                plan, reason = plan_font(font, use.codes, files, avoid.get(ref, set()))
            else:
                plan, reason = _plan_blank(font, files, avoid.get(ref, set()))
            if plan is None:
                if put_back and ref in put_back:
                    # every free font that fits was tried and looked different: say so
                    decision.reason = put_back[ref]
                    report.undone.append(decision)
                else:
                    decision.reason = reason
                    report.left.append(decision)
                continue
            try:
                decision.embedded_as, decision.base_font = _apply(pdf, plan)
                decision.stem = plan.stem
            except Exception as exc:  # a font file we cannot subset: leave the font alone
                log.info("embedding %s failed: %s", decision.font, type(exc).__name__)
                decision.reason = "the free font could not be prepared"
                report.left.append(decision)
                continue
            report.embedded.append(decision)
        pdf.save(dst)
    return report


def _plan_blank(
    font: pikepdf.Dictionary, files: dict[str, Path], avoid: set[str]
) -> tuple[_Plan | None, str]:
    """A font that is chosen but draws nothing yet, such as an empty form field's: embed the
    plain letters the field could show, or at least the space, so the font is embedded."""
    names = code_names(font) or {}
    plain = {c for c in range(32, 127) if names.get(c) not in (None, ".notdef")}
    plan, reason = plan_font(font, plain, files, avoid) if plain else (None, "")
    if plan is None and 32 in plain:
        plan, reason = plan_font(font, {32}, files, avoid)
    return plan, reason or "it has no letters that a free font can take"


def _has_untried(d: FontDecision, tried: set[str]) -> bool:
    choice = substitute_for(d.font)
    if choice is None:
        return False
    files = available_fonts()
    return any(stem not in tried and stem in files for stem in candidates(*choice))


def embed_fonts_checked(src: Path, dst: Path, max_rounds: int = 4) -> EmbedReport:
    """Embed, then render every changed page before and after and compare letter by letter.

    A font whose letters look different on a page (missing, another letter, heavier,
    lighter, another typeface), or whose page changed outside the letters, is put back as it
    was and the file is embedded again without it. PDFium names a letter's font by the free
    font's name, so every font embedded as that name on that page is put back.
    """
    from a11y_engine.structure.verify import letter_check

    undo: dict[str, str] = {}
    avoid: dict[str, set[str]] = {}  # free fonts put back, by font object; the next is tried
    first_reason: dict[str, str] = {}
    for _ in range(max_rounds):
        report = embed_fonts(src, dst, undo, avoid, first_reason)
        if not report.embedded:
            return report
        check = letter_check(src, dst, report.pages_changed(), report.font_names())
        report.check = check.summary()
        failed = check.failures()
        if not failed:
            return report
        for (page, name), reason in sorted(failed.items()):
            for d in report.embedded:
                if page in d.pages and name in (d.base_font, d.embedded_as):
                    first_reason.setdefault(
                        d.object, f"with {d.embedded_as}, on page {page} {reason}"
                    )
                    avoid.setdefault(d.object, set()).add(d.stem)
        for d in report.embedded:
            # no other free font left to try: put it back, with the first font's reason
            if d.object in avoid and not _has_untried(d, avoid[d.object]):
                undo.setdefault(d.object, first_reason[d.object])
    # Still failing after the last round: put every font back.
    for ref, reason in first_reason.items():
        undo.setdefault(ref, reason)
    for d in report.embedded:
        undo.setdefault(d.object, "the check could not confirm an unchanged page")
    report = embed_fonts(src, dst, undo, avoid, first_reason)
    return report
