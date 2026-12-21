"""Font fixes that change no glyph on the page.

1. ToUnicode maps for simple fonts that lack one (veraPDF 7.21.7-1). The map is built only
   from what the file itself states: an explicit /Encoding (with /Differences) or the
   encoding inside an embedded Type 1 font program, translated through the Adobe Glyph
   List. Glyph names without a standard meaning are left out rather than guessed, and
   symbolic TrueType fonts with no /Encoding are skipped.
2. /CIDToGIDMap /Identity on embedded CIDFontType2 fonts that omit it (7.21.3.2-1). The PDF
   specification already defines a missing map as Identity, so this only writes it down.
3. Removing an incomplete /CIDSet from CID font descriptors (7.21.4.2-2). PDF/UA does not
   require a CIDSet, and viewers do not use it to draw.

4. Fonts whose glyphs are named only by number ("G36", the TrueType glyph index, as the
   Windows PostScript driver writes them into "MSTT31..." Type 1 fonts). Such text reads
   as letters shifted by a constant ("6WDQGDUG" for "Standard"). The numbers follow the
   TrueType standard glyph order (the 258 Macintosh names) in the common Windows fonts,
   which gives each glyph its letter; this is a guess about the font, so the maps are kept
   only when the document's text then reads as words of a language and did not before.

Fonts that are not embedded (7.21.4.1-1) are not touched: embedding a substitute font
would change how the page looks.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pikepdf
from pdfminer.pdfdocument import PDFDocument
from pdfminer.pdffont import PDFFont, PDFSimpleFont
from pdfminer.pdfinterp import PDFResourceManager
from pdfminer.pdfpage import PDFPage
from pdfminer.pdfparser import PDFParser
from pdfminer.pdftypes import PDFObjRef

logging.getLogger("pdfminer").setLevel(logging.ERROR)
log = logging.getLogger(__name__)

_SIMPLE = {"/Type1", "/MMType1", "/TrueType", "/Type3"}

# Glyph names used by TeX math fonts (CMEX, CMSY, CMMI, txfonts) that the Adobe Glyph List
# does not cover. Size variants ("big", "Big", "bigg", "Bigg", "text", "display") share a
# meaning, so they are matched by stem below.
TEX_GLYPHS = {
    "summation": "\u2211",
    "product": "\u220f",
    "coproduct": "\u2210",
    "integral": "\u222b",
    "contintegral": "\u222e",
    "union": "\u222a",
    "intersection": "\u2229",
    "unionmulti": "\u228e",
    "logicaland": "\u2227",
    "logicalor": "\u2228",
    "circledot": "\u2299",
    "circleplus": "\u2295",
    "circlemultiply": "\u2297",
    "unionsq": "\u2294",
    "radical": "\u221a",
    "parenleft": "(",
    "parenright": ")",
    "bracketleft": "[",
    "bracketright": "]",
    "braceleft": "{",
    "braceright": "}",
    "angbracketleft": "\u27e8",
    "angbracketright": "\u27e9",
    "floorleft": "\u230a",
    "floorright": "\u230b",
    "ceilingleft": "\u2308",
    "ceilingright": "\u2309",
    "slash": "/",
    "backslash": "\\",
    "bar": "|",
    "bardbl": "\u2016",
    "hatwide": "\u0302",
    "tildewide": "\u0303",
    "arrowvertex": "\u23d0",
    "braceex": "\u23aa",
    "minus": "\u2212",
    "periodcentered": "\u00b7",
    "multiply": "\u00d7",
    "asteriskmath": "\u2217",
    "divide": "\u00f7",
    "diamondmath": "\u22c4",
    "plusminus": "\u00b1",
    "minusplus": "\u2213",
    "equivasymptotic": "\u224d",
    "equivalence": "\u2261",
    "reflexsubset": "\u2286",
    "reflexsuperset": "\u2287",
    "lessequal": "\u2264",
    "greaterequal": "\u2265",
    "similar": "\u223c",
    "approxequal": "\u2248",
    "propersubset": "\u2282",
    "propersuperset": "\u2283",
    "lessmuch": "\u226a",
    "greatermuch": "\u226b",
    "arrowleft": "\u2190",
    "arrowright": "\u2192",
    "arrowup": "\u2191",
    "arrowdown": "\u2193",
    "arrowboth": "\u2194",
    "arrowdblleft": "\u21d0",
    "arrowdblright": "\u21d2",
    "arrowdblboth": "\u21d4",
    "prime": "\u2032",
    "infinity": "\u221e",
    "element": "\u2208",
    "owner": "\u220b",
    "emptyset": "\u2205",
    "nabla": "\u2207",
    "universal": "\u2200",
    "existential": "\u2203",
    "negationslash": "\u0338",
    "partialdiff": "\u2202",
    "openbullet": "\u25e6",
    "dagger": "\u2020",
    "daggerdbl": "\u2021",
    "section": "\u00a7",
    "paragraph": "\u00b6",
    "proportional": "\u221d",
    "turnstileleft": "\u22a2",
    "perpendicular": "\u22a5",
    "followsequal": "\u2ab0",
    "precedesequal": "\u2aaf",
    "follows": "\u227b",
    "precedes": "\u227a",
    "dotlessi": "\u0131",
    "dotlessj": "\u0237",
    "epsilon1": "\u03f5",
    "theta1": "\u03d1",
    "pi1": "\u03d6",
    "rho1": "\u03f1",
    "sigma1": "\u03c2",
    "phi1": "\u03d5",
    "vector": "\u20d7",
    "tie": "\u2040",
    "star": "\u22c6",
    "triangle": "\u25b3",
}
_SIZE = ("display", "text", "Bigg", "bigg", "Big", "big", "bt", "tp", "ex", "mid")
_BAD_UNICODE = {"\x00", "\ufeff", "\ufffe", "\ufffd"}


_GID_NAME = re.compile(r"^G([0-9A-Fa-f]{2,4})$")


@dataclass
class FontReport:
    tounicode_added: list[str] = field(default_factory=list)
    # fonts named by glyph number whose text map comes from the standard glyph order
    glyph_order_maps: list[str] = field(default_factory=list)
    tounicode_skipped: list[dict[str, str]] = field(default_factory=list)
    cidtogid_added: list[str] = field(default_factory=list)
    cidset_removed: list[str] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(self.tounicode_added or self.cidtogid_added or self.cidset_removed)

    def as_dict(self) -> dict[str, Any]:
        return {
            "tounicode_added": self.tounicode_added,
            "glyph_order_maps": self.glyph_order_maps,
            "tounicode_skipped": self.tounicode_skipped,
            "cidtogid_added": self.cidtogid_added,
            "cidset_removed": self.cidset_removed,
        }


def _miner_fonts(path: Path) -> dict[int, PDFFont]:
    """pdfminer font objects keyed by object number, for every font a page uses."""
    out: dict[int, PDFFont] = {}
    rsrc = PDFResourceManager(caching=True)
    with path.open("rb") as fh:
        doc = PDFDocument(PDFParser(fh))
        for page in PDFPage.create_pages(doc):
            res = page.resources or {}
            fonts = res.get("Font")
            if isinstance(fonts, PDFObjRef):
                fonts = fonts.resolve()
            if not isinstance(fonts, dict):
                continue
            for ref in fonts.values():
                if not isinstance(ref, PDFObjRef) or ref.objid in out:
                    continue
                spec = ref.resolve()
                if not isinstance(spec, dict):
                    continue
                try:
                    out[ref.objid] = rsrc.get_font(ref.objid, spec)
                except Exception as exc:  # a damaged font: leave it alone
                    log.info("font %s: %s", ref.objid, type(exc).__name__)
    return out


_STANDARD_LATIN = {
    f"/{family}{style}"
    for family, styles in {
        "Times": ("-Roman", "-Bold", "-Italic", "-BoldItalic"),
        "Helvetica": ("", "-Bold", "-Oblique", "-BoldOblique"),
        "Courier": ("", "-Bold", "-Oblique", "-BoldOblique"),
    }.items()
    for style in styles
}


def _encoding_is_stated(font: pikepdf.Dictionary) -> bool:
    enc = font.get("/Encoding")
    if enc is not None:
        return True
    if str(font.get("/BaseFont", "")) in _STANDARD_LATIN:
        return True  # the standard Latin fonts use StandardEncoding by definition
    subtype = str(font.get("/Subtype", ""))
    if subtype in ("/Type1", "/MMType1"):
        desc = font.get("/FontDescriptor")
        return desc is not None and "/FontFile" in desc  # built-in encoding in the program
    return False


def tex_unicode(name: str) -> str | None:
    if name in TEX_GLYPHS:
        return TEX_GLYPHS[name]
    for suffix in _SIZE:
        if name.endswith(suffix) and name[: -len(suffix)] in TEX_GLYPHS:
            return TEX_GLYPHS[name[: -len(suffix)]]
    return None


_DUP = re.compile(rb"dup\s+(\d+)\s*/([^\s/\[\]{}()<>]+)\s+put")


def glyph_names(font: pikepdf.Dictionary) -> dict[int, str]:
    """Code to glyph name, from /Differences and from an embedded Type 1 program."""
    names: dict[int, str] = {}
    desc = font.get("/FontDescriptor")
    ff = desc.get("/FontFile") if isinstance(desc, pikepdf.Dictionary) else None
    if isinstance(ff, pikepdf.Stream):
        try:
            data = ff.read_bytes()
            clear = data[: int(ff.get("/Length1", len(data)))]
            for code, name in _DUP.findall(clear[:200_000]):
                names[int(code)] = name.decode("latin-1")
        except (pikepdf.PdfError, ValueError) as exc:  # unreadable program: no names from it
            log.info("font program: %s", type(exc).__name__)
    enc = font.get("/Encoding")
    if isinstance(enc, pikepdf.Dictionary):
        code = 0
        for item in enc.get("/Differences", pikepdf.Array()):
            if isinstance(item, int):
                code = int(item)
            elif isinstance(item, pikepdf.Name):
                names[code] = str(item)[1:]
                code += 1
    return names


def _cmap(mapping: dict[int, str]) -> bytes:
    lines = [
        "/CIDInit /ProcSet findresource begin",
        "12 dict begin",
        "begincmap",
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
        "/CMapName /Adobe-Identity-UCS def",
        "/CMapType 2 def",
        "1 begincodespacerange",
        "<00> <FF>",
        "endcodespacerange",
    ]
    items = sorted(mapping.items())
    for start in range(0, len(items), 100):
        chunk = items[start : start + 100]
        lines.append(f"{len(chunk)} beginbfchar")
        for code, text in chunk:
            hexes = "".join(f"{b:02X}" for b in text.encode("utf-16-be"))
            lines.append(f"<{code:02X}> <{hexes}>")
        lines.append("endbfchar")
    lines += ["endcmap", "CMapName currentdict /CMap defineresource pop", "end", "end"]
    return ("\n".join(lines) + "\n").encode("ascii")


def fix_fonts(src: Path, dst: Path) -> FontReport:
    report = FontReport()
    miner = _miner_fonts(src)
    numbered: list[tuple[pikepdf.Dictionary, str, dict[int, str]]] = []
    with pikepdf.open(src) as pdf:
        for obj in pdf.objects:
            if not isinstance(obj, pikepdf.Dictionary) or obj.get("/Type") != pikepdf.Name.Font:
                continue
            font = obj
            name = str(font.get("/BaseFont", font.objgen))
            subtype = str(font.get("/Subtype", ""))
            if subtype in _SIMPLE:
                gmap = {} if "/ToUnicode" in font else glyph_order_map(font)
                if gmap:  # names that are only numbers: no standard meaning to read
                    numbered.append((font, name, gmap))
                else:
                    _add_tounicode(pdf, font, name, miner.get(font.objgen[0]), report)
            if subtype == "/Type0":
                _fix_cid(font, name, report)
        if numbered:
            _add_glyph_order_maps(pdf, src, numbered, report)
        pdf.save(dst)
    return report


def glyph_order_map(font: pikepdf.Dictionary) -> dict[int, str]:
    """Code to text for a simple font whose glyphs are all named by number ("G36"), read
    through the TrueType standard glyph order. Empty when any name is not a number."""
    from fontTools.agl import toUnicode
    from fontTools.ttLib.standardGlyphOrder import standardGlyphOrder

    names = glyph_names(font)
    if not names:
        return {}
    out: dict[int, str] = {}
    for code, gname in names.items():
        m = _GID_NAME.match(gname)
        if m is None:
            return {}
        gid = int(m.group(1), 16)
        if 3 <= gid < len(standardGlyphOrder) and 0 <= code <= 255:
            text = toUnicode(standardGlyphOrder[gid])
            if text and not (set(text) & _BAD_UNICODE):
                out[code] = text
    return out


def _add_glyph_order_maps(
    pdf: pikepdf.Pdf,
    src: Path,
    numbered: list[tuple[pikepdf.Dictionary, str, dict[int, str]]],
    report: FontReport,
) -> None:
    """Try the glyph-order maps; keep them only if the text then reads as words."""
    import tempfile

    from a11y_engine.pdf.language import reads_as_words
    from a11y_engine.pdf.text import extract_text

    before = reads_as_words("\n".join(extract_text(src, max_pages=3)))
    for font, _, gmap in numbered:
        font.ToUnicode = pdf.make_stream(_cmap(gmap))
    with tempfile.TemporaryDirectory() as tmp:
        trial = Path(tmp) / "trial.pdf"
        pdf.save(trial)
        after = reads_as_words("\n".join(extract_text(trial, max_pages=3)))
    keep = after is True and before is not True
    for font, name, _ in numbered:
        if keep:
            report.tounicode_added.append(name)
            report.glyph_order_maps.append(name)
        else:
            del font["/ToUnicode"]
            report.tounicode_skipped.append(
                {"font": name, "reason": "glyphs named by number; the text did not read as words"}
            )


def _add_tounicode(
    pdf: pikepdf.Pdf,
    font: pikepdf.Dictionary,
    name: str,
    mfont: PDFFont | None,
    report: FontReport,
) -> None:
    """Add a ToUnicode map, or fill gaps in an existing one. Existing entries never change."""
    has_map = "/ToUnicode" in font
    if not has_map and not _encoding_is_stated(font):
        report.tounicode_skipped.append({"font": name, "reason": "no stated encoding"})
        return
    if not isinstance(mfont, PDFSimpleFont):
        report.tounicode_skipped.append({"font": name, "reason": "font not readable"})
        return
    existing: dict[int, str] = {}
    umap = getattr(mfont, "unicode_map", None)
    if has_map:
        if umap is None or not hasattr(umap, "cid2unichr"):
            return
        existing = {int(k): v for k, v in umap.cid2unichr.items()}
    derived: dict[int, str] = {}
    if not has_map:
        derived = {int(k): v for k, v in mfont.cid2unicode.items()}
    for code, gname in glyph_names(font).items():
        if code not in derived:
            text = tex_unicode(gname)
            if text:
                derived[code] = text
    mapping = dict(existing)
    added = 0
    for code, text in derived.items():
        if 0 <= code <= 255 and code not in mapping and text and not (set(text) & _BAD_UNICODE):
            mapping[code] = text
            added += 1
    if not added:
        if not has_map:
            report.tounicode_skipped.append({"font": name, "reason": "no standard glyph names"})
        return
    font.ToUnicode = pdf.make_stream(_cmap(mapping))
    report.tounicode_added.append(name + (" (gaps filled)" if has_map else ""))


def _fix_cid(font: pikepdf.Dictionary, name: str, report: FontReport) -> None:
    for desc in font.get("/DescendantFonts", pikepdf.Array()):
        if not isinstance(desc, pikepdf.Dictionary):
            continue
        fd = desc.get("/FontDescriptor")
        embedded = isinstance(fd, pikepdf.Dictionary) and any(
            k in fd for k in ("/FontFile", "/FontFile2", "/FontFile3")
        )
        cid2 = str(desc.get("/Subtype", "")) == "/CIDFontType2"
        if cid2 and embedded and "/CIDToGIDMap" not in desc:
            desc.CIDToGIDMap = pikepdf.Name.Identity
            report.cidtogid_added.append(name)
        if isinstance(fd, pikepdf.Dictionary) and "/CIDSet" in fd:
            del fd["/CIDSet"]
            report.cidset_removed.append(name)
