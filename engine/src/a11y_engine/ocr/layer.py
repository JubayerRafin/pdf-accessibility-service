"""Write OCR results into a PDF as an invisible text layer.

The layer is drawn after everything the page already draws, in text render mode 3 (neither
filled nor stroked), with a font whose only glyph is empty. It is never painted, so the page
looks exactly as before; it is only there to be found, selected, copied and read aloud.

Each page that gets a layer ends up as

    q  <the page's own content, untouched>  Q
    q BT 3 Tr /A11yOcrText 1 Tf  (a Tm and a Tj per word)  ET Q

The first q/Q pair keeps the page's own graphics state (a scan usually sets a matrix to
draw its image) from leaking into the layer. `strip_layer` takes exactly these operators out
again, so the integrity check can prove that every original drawing operator is still there,
unchanged and in order.

Word positions come from the OCR engine as four corners (top left, top right, bottom right,
bottom left) in the pixels of the rendered page. Every word of a line gets the line's height,
so the structure step sees one font size per line, and the space after a word runs to the
start of the next word, so copied text keeps its spaces.
"""

from __future__ import annotations

import math
import zlib
from dataclasses import dataclass, field
from importlib.resources import files
from pathlib import Path
from typing import Any

import pikepdf
from pikepdf import Array, Dictionary, Name, Operator

FONT_KEY = "/A11yOcrText"
FONT_NAME = "GlyphLessFont"
GLYPH_WIDTH = 500  # in 1/1000 em, the same in the font program and the PDF widths

Point = tuple[float, float]


@dataclass
class OcrWord:
    text: str
    quad: tuple[Point, Point, Point, Point]  # tl, tr, br, bl in rendered-page pixels
    confidence: float  # 0..1


@dataclass
class OcrLine:
    words: list[OcrWord] = field(default_factory=list)
    height: float | None = None  # pixels; when the engine knows the row height


@dataclass
class PageText:
    """OCR result for one page, in the pixels of the page rendered at `scale` (px per point)."""

    index: int
    scale: float
    lines: list[OcrLine] = field(default_factory=list)

    def words(self) -> list[OcrWord]:
        return [w for ln in self.lines for w in ln.words]

    def to_json(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "scale": self.scale,
            "lines": [
                {
                    "height": ln.height,
                    "words": [
                        [
                            w.text,
                            [[round(x, 2), round(y, 2)] for x, y in w.quad],
                            round(w.confidence, 4),
                        ]
                        for w in ln.words
                    ],
                }
                for ln in self.lines
            ],
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> PageText:
        lines = []
        for ln in data["lines"]:
            words = []
            for text, quad, conf in ln["words"]:
                q = [(float(x), float(y)) for x, y in quad]
                words.append(OcrWord(str(text), (q[0], q[1], q[2], q[3]), float(conf)))
            lines.append(OcrLine(words, ln.get("height")))
        return cls(int(data["index"]), float(data["scale"]), lines)


# ----------------------------------------------------------------------------- font


def _to_unicode_cmap() -> bytes:
    """Codes are UTF-16 code units of BMP characters, so code N stands for U+N."""
    ranges = [
        f"<{hi:02X}00> <{hi:02X}FF> <{hi:02X}00>" for hi in range(256) if not 0xD8 <= hi <= 0xDF
    ]
    chunks = []
    for i in range(0, len(ranges), 100):
        part = ranges[i : i + 100]
        chunks.append(f"{len(part)} beginbfrange\n" + "\n".join(part) + "\nendbfrange")
    body = "\n".join(chunks)
    return (
        "/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n"
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
        "/CMapName /Adobe-Identity-UCS def\n/CMapType 2 def\n"
        "1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n"
        f"{body}\nendcmap\nCMapName currentdict /CMap defineresource pop\nend\nend\n"
    ).encode("ascii")


def make_font(pdf: pikepdf.Pdf) -> Any:
    """The Type 0 font of the layer: embedded, with widths and a Unicode map (PDF/UA 7.21)."""
    program = files("a11y_engine.ocr").joinpath("glyphless.ttf").read_bytes()
    font_file = pdf.make_stream(program)
    font_file.Length1 = len(program)
    descriptor = pdf.make_indirect(
        Dictionary(
            Type=Name.FontDescriptor,
            FontName=Name("/" + FONT_NAME),
            Flags=5,  # fixed pitch, symbolic
            FontBBox=Array([0, 0, GLYPH_WIDTH, 1000]),
            ItalicAngle=0,
            Ascent=1000,
            Descent=0,
            CapHeight=1000,
            StemV=80,
            FontFile2=font_file,
        )
    )
    # Every CID (the character's code point) draws glyph 1, the empty one.
    cid_to_gid = pdf.make_stream(zlib.compress(b"\x00\x01" * 65536, 9))
    cid_to_gid.Filter = Name.FlateDecode
    cid_font = pdf.make_indirect(
        Dictionary(
            Type=Name.Font,
            Subtype=Name.CIDFontType2,
            BaseFont=Name("/" + FONT_NAME),
            CIDSystemInfo=Dictionary(
                Registry=pikepdf.String("Adobe"),
                Ordering=pikepdf.String("Identity"),
                Supplement=0,
            ),
            FontDescriptor=descriptor,
            DW=GLYPH_WIDTH,
            CIDToGIDMap=cid_to_gid,
        )
    )
    return pdf.make_indirect(
        Dictionary(
            Type=Name.Font,
            Subtype=Name.Type0,
            BaseFont=Name("/" + FONT_NAME),
            Encoding=Name("/Identity-H"),
            DescendantFonts=Array([cid_font]),
            ToUnicode=pdf.make_stream(_to_unicode_cmap()),
        )
    )


# ------------------------------------------------------------------------- geometry


def _encode(text: str) -> bytes:
    """UTF-16BE of BMP characters; anything outside the BMP or invisible becomes U+FFFD."""
    out = bytearray()
    for ch in text:
        cp = ord(ch)
        if cp > 0xFFFF or 0xD800 <= cp <= 0xDFFF or (cp < 0x20 and ch != " "):
            cp = 0xFFFD
        out += cp.to_bytes(2, "big")
    return bytes(out)


def page_matrix(page: pikepdf.Page, scale: float) -> tuple[float, ...]:
    """Affine map (a, b, c, d, e, f) from rendered-page pixels to PDF user space.

    PDFium renders the crop box, turned by /Rotate (clockwise), `scale` pixels per point.
    x' = a*u + c*v + e, y' = b*u + d*v + f.
    """
    box = [float(v) for v in (page.obj.get("/CropBox") or page.mediabox)]
    mb = [float(v) for v in page.mediabox]
    # a crop box is clipped to the media box when rendered
    x0, y0 = max(box[0], mb[0]), max(box[1], mb[1])
    x1, y1 = min(box[2], mb[2]), min(box[3], mb[3])
    w, h = x1 - x0, y1 - y0
    rot = int(page.obj.get("/Rotate", 0) or 0) % 360
    k = 1.0 / scale
    if rot == 90:  # u runs down the page's left edge... see the tests for each case
        return (0.0, k, k, 0.0, x0, y0)
    if rot == 180:
        return (-k, 0.0, 0.0, k, x0 + w, y0)
    if rot == 270:
        return (0.0, -k, -k, 0.0, x0 + w, y0 + h)
    return (k, 0.0, 0.0, -k, x0, y1)


def _apply(m: tuple[float, ...], p: Point) -> Point:
    return (m[0] * p[0] + m[2] * p[1] + m[4], m[1] * p[0] + m[3] * p[1] + m[5])


def _vec(m: tuple[float, ...], v: Point) -> Point:
    return (m[0] * v[0] + m[2] * v[1], m[1] * v[0] + m[3] * v[1])


def _sub(a: Point, b: Point) -> Point:
    return (a[0] - b[0], a[1] - b[1])


def _len(v: Point) -> float:
    return math.hypot(v[0], v[1])


def _line_ops(
    line: OcrLine, m: tuple[float, ...]
) -> tuple[list[pikepdf.ContentStreamInstruction], list[float]]:
    words = [w for w in line.words if w.text.strip()]
    if not words:
        return [], []
    heights = [_len(_sub(w.quad[0], w.quad[3])) for w in words]
    height = line.height or max(sorted(heights)[len(heights) // 2], 1.0)  # one size per line
    ops: list[pikepdf.ContentStreamInstruction] = []
    confs: list[float] = []
    for i, w in enumerate(words):
        bl, br, tl = w.quad[3], w.quad[2], w.quad[0]
        along = _sub(br, bl)
        if _len(along) < 0.5:
            continue
        unit = (along[0] / _len(along), along[1] / _len(along))
        up_raw = _sub(tl, bl)
        # "up" is perpendicular to the baseline, on the side of the word's top edge
        up = (unit[1], -unit[0])
        if up[0] * up_raw[0] + up[1] * up_raw[1] < 0:
            up = (-up[0], -up[1])
        text = w.text.strip()
        width = _len(along)
        if i + 1 < len(words):
            gap = _sub(words[i + 1].quad[3], bl)
            reach = gap[0] * unit[0] + gap[1] * unit[1]
            if reach > width:
                text += " "
                width = reach
        n = len(text)
        sx = width / (n * GLYPH_WIDTH / 1000)
        a = _vec(m, (unit[0] * sx, unit[1] * sx))
        c = _vec(m, (up[0] * height, up[1] * height))
        o = _apply(m, bl)
        ops.append(
            pikepdf.ContentStreamInstruction(
                [
                    round(a[0], 4),
                    round(a[1], 4),
                    round(c[0], 4),
                    round(c[1], 4),
                    round(o[0], 3),
                    round(o[1], 3),
                ],
                Operator("Tm"),
            )
        )
        ops.append(
            pikepdf.ContentStreamInstruction([pikepdf.String(_encode(text))], Operator("Tj"))
        )
        confs.append(w.confidence)
    return ops, confs


def layer_ops(
    pt: PageText, m: tuple[float, ...]
) -> tuple[list[pikepdf.ContentStreamInstruction], list[float]]:
    """The layer's operators for one page, and the confidence of each word written."""
    body: list[pikepdf.ContentStreamInstruction] = []
    confs: list[float] = []
    for line in pt.lines:
        ops, c = _line_ops(line, m)
        body += ops
        confs += c
    if not body:
        return [], []
    head = [
        pikepdf.ContentStreamInstruction([], Operator("q")),
        pikepdf.ContentStreamInstruction([], Operator("BT")),
        pikepdf.ContentStreamInstruction([3], Operator("Tr")),
        pikepdf.ContentStreamInstruction([Name(FONT_KEY), 1], Operator("Tf")),
    ]
    tail = [
        pikepdf.ContentStreamInstruction([], Operator("ET")),
        pikepdf.ContentStreamInstruction([], Operator("Q")),
    ]
    return head + body + tail, confs


def _inherited_resources(node: Any) -> Any:
    seen = 0
    while node is not None and seen < 32:
        res = node.get("/Resources")
        if isinstance(res, pikepdf.Dictionary):
            return res
        node = node.get("/Parent")
        seen += 1
    return Dictionary()


def add_text_layer(src: Path, dst: Path, pages: list[PageText]) -> dict[int, list[float]]:
    """Add the layer to the given pages.

    Returns, for each page that got a layer (0-based), the confidence of every word written,
    in writing order.
    """
    done: dict[int, list[float]] = {}
    with pikepdf.open(src) as pdf:
        font = None
        for pt in pages:
            page = pdf.pages[pt.index]
            ops, confs = layer_ops(pt, page_matrix(page, pt.scale))
            if not ops:
                continue
            if font is None:
                font = make_font(pdf)
            res = page.obj.get("/Resources")
            if res is None:
                # resources inherited from a parent Pages node: copy them onto the page first
                res = Dictionary({str(k): v for k, v in _inherited_resources(page.obj).items()})
                page.obj.Resources = res
            fonts = res.get("/Font")
            if fonts is None:
                res.Font = Dictionary()
                fonts = res.Font
            if FONT_KEY in fonts:
                raise ValueError("page already has a font named like the OCR font")
            fonts[FONT_KEY] = font
            own = pikepdf.parse_content_stream(page)
            new = [
                pikepdf.ContentStreamInstruction([], Operator("q")),
                *own,
                pikepdf.ContentStreamInstruction([], Operator("Q")),
                *ops,
            ]
            page.obj.Contents = pdf.make_stream(pikepdf.unparse_content_stream(new))
            done[pt.index] = confs
        pdf.save(dst)
    return done


# ------------------------------------------------------------------------- checking


def _is(item: Any, op: str) -> bool:
    return not isinstance(item, pikepdf.ContentStreamInlineImage) and str(item.operator) == op


def strip_layer(items: list[Any]) -> list[Any] | None:
    """The page's own operators without the OCR layer, or None when there is no layer.

    `items` are the page's operators with marked-content operators already taken out.
    """
    if (
        len(items) < 7
        or not _is(items[0], "q")
        or not _is(items[-1], "Q")
        or not _is(items[-2], "ET")
    ):
        return None
    # the layer starts at the last "q BT 3 Tr /A11yOcrText 1 Tf"
    for start in range(len(items) - 6, 0, -1):
        if (
            _is(items[start], "q")
            and _is(items[start + 1], "BT")
            and _is(items[start + 2], "Tr")
            and _is(items[start + 3], "Tf")
            and str(items[start + 3].operands[0]) == FONT_KEY
        ):
            body = items[start + 4 : -2]
            if all(_is(i, "Tm") or _is(i, "Tj") for i in body) and _is(items[start - 1], "Q"):
                return items[1 : start - 1]
            return None
    return None
