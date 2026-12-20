"""Read scanned pages and add the invisible text layer: the text_layer stage's work.

For each page that `detect` calls a scan:
1. render it with PDFium at 300 dpi (less for very large pages, so a page stays under 12
   million pixels);
2. read it with Tesseract, in the language of the file: the first page with enough text is
   read with every configured language, its language is guessed, and from then on only that
   language's model is used (accents come out better that way); when the text came out
   sideways or upside down (few words, low confidence), ask Tesseract's orientation check and
   read the turned image again;
3. when Tesseract is unsure (confidence under `hybrid_below`), read it again with PaddleOCR
   and keep that reading: the hybrid of ADR 15;
4. drop words that sit on real text the page already has (a stamped page number, say), so
   nothing is read twice;
5. write all pages' words as one invisible layer (layer.py).

Pages are reported with their engine, confidence and timing. A page whose reading is
uncertain is marked for the reviewer, and so is every page that was not read (no OCR models,
or the time budget ran out).
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pikepdf
import pypdfium2 as pdfium

from a11y_engine.ocr.detect import PageScan, scan_file
from a11y_engine.ocr.engines import (
    EngineResult,
    OcrUnavailable,
    PaddleEngine,
    TesseractEngine,
    models_dir,
)
from a11y_engine.ocr.layer import OcrLine, OcrWord, PageText, add_text_layer, page_matrix

log = logging.getLogger(__name__)

DPI = 300
MAX_PIXELS = 12_000_000
# Calibrated on the research set (ADR 15): under these the reading is called uncertain.
UNCERTAIN_PAGE = 0.80  # mean word confidence of the kept reading
LOW_WORD = 0.60  # a word under this counts as a low-confidence word
UNCERTAIN_LOW_SHARE = 0.25  # share of low-confidence words that makes a page uncertain

_lock = threading.Lock()
_engines: dict[tuple[str, str], Any] = {}


@dataclass
class OcrPage:
    index: int
    engine: str = ""
    words: int = 0
    confidence: float = 0.0
    low_share: float = 0.0
    turned: int = 0  # degrees the image was turned counter-clockwise to read it upright
    seconds: float = 0.0
    dropped_on_text: int = 0
    tesseract_confidence: float | None = None
    uncertain: bool = False
    # regions of the scan with ink but no text (a photo, chart or logo), as PDF boxes
    pictures: list[tuple[float, float, float, float]] = field(default_factory=list)
    # confidence of each word, in the order the layer writes them (layout maps them to blocks)
    word_confidences: list[float] = field(default_factory=list)


@dataclass
class OcrReport:
    scanned: list[int] = field(default_factory=list)  # pages that needed OCR (0-based)
    read: list[OcrPage] = field(default_factory=list)  # pages that got a text layer
    not_read: dict[int, str] = field(default_factory=dict)  # page -> reason
    scanner_layers: list[int] = field(default_factory=list)  # scans that came with a layer
    partly_scanned: list[int] = field(default_factory=list)  # big picture, a little text
    unavailable: str = ""
    seconds: float = 0.0
    texts: list[PageText] = field(default_factory=list)  # what the layer holds, to write it again

    def page(self, index: int) -> OcrPage | None:
        return next((p for p in self.read if p.index == index), None)

    def as_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out.pop("texts", None)
        for p in out["read"]:
            p.pop("word_confidences", None)
        out["pages_read"] = len(self.read)
        out["uncertain_pages"] = [p.index + 1 for p in self.read if p.uncertain]
        return out


def _engine(kind: str, languages: str, threads: int) -> Any:
    key = (kind, languages)
    with _lock:
        if key not in _engines:
            where = models_dir()
            _engines[key] = (
                TesseractEngine(where, languages)
                if kind == "tesseract"
                else PaddleEngine(where, threads)
            )
        return _engines[key]


def release_engines() -> None:
    """Drop the loaded OCR models, so the table models that load next have the memory."""
    import gc

    with _lock:
        for eng in _engines.values():
            close = getattr(eng, "close", None)
            if close is not None:
                close()
        _engines.clear()
    gc.collect()


def _render(path: Path, index: int) -> tuple[np.ndarray, float]:
    doc = pdfium.PdfDocument(str(path))
    try:
        page = doc[index]
        w, h = page.get_size()
        scale = DPI / 72
        if w * h * scale * scale > MAX_PIXELS:
            scale = (MAX_PIXELS / (w * h)) ** 0.5
        bitmap = page.render(scale=scale, may_draw_forms=True)
        image = np.asarray(bitmap.to_pil().convert("RGB")).copy()
        bitmap.close()
        page.close()
        return image, scale
    finally:
        doc.close()


def _turn_back(lines: list[OcrLine], k: int, shape: tuple[int, ...]) -> list[OcrLine]:
    """Map corners read on np.rot90(image, k) back to the pixels of the original image.

    np.rot90 turns counter-clockwise: a point (x, y) of the turned image came from
    (height_of_turned - y, x) of the image before that quarter turn.
    """
    if k % 4 == 0:
        return lines
    h, w = shape[0], shape[1]
    out: list[OcrLine] = []
    for ln in lines:
        new = OcrLine(height=ln.height)
        for wd in ln.words:
            quad = []
            for x, y in wd.quad:
                tw, th = (w, h) if k % 2 == 0 else (h, w)  # size of the turned image
                for _ in range(k % 4):
                    x, y = th - y, x
                    tw, th = th, tw
                quad.append((x, y))
            new.words.append(OcrWord(wd.text, (quad[0], quad[1], quad[2], quad[3]), wd.confidence))
        out.append(new)
    return out


RULE_CHARS = "|¦"


def drop_rules(lines: list[OcrLine]) -> int:
    """Remove the table and box rules that OCR reads as "|" at the ends of words.

    A word that is only rules is dropped; a rule glued to a word's start or end is cut off
    and the word's box is narrowed by the same share. Returns how many words were dropped.
    """
    dropped = 0
    for ln in lines:
        keep = []
        for w in ln.words:
            text = w.text
            core = text.strip(RULE_CHARS + " ")
            if not core:
                dropped += 1
                continue
            if core != text:
                start = text.index(core)
                n = len(text)
                t0, t1 = start / n, (start + len(core)) / n
                tl, tr, br, bl = w.quad

                def at(
                    a: tuple[float, float], b: tuple[float, float], t: float
                ) -> tuple[float, float]:
                    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)

                w = OcrWord(
                    core,
                    (at(tl, tr, t0), at(tl, tr, t1), at(bl, br, t1), at(bl, br, t0)),
                    w.confidence,
                )
            keep.append(w)
        ln.words = keep
    return dropped


def _sideways(result: EngineResult) -> bool:
    """Most longer words are taller than wide: the text runs up or down the image."""
    sizes = [
        (abs(w.quad[1][0] - w.quad[0][0]), abs(w.quad[3][1] - w.quad[0][1]))
        for ln in result.lines
        for w in ln.words
        if len(w.text) >= 4
    ]
    return bool(sizes) and sum(h > w for w, h in sizes) > len(sizes) / 2


def _read_page(
    image: np.ndarray, languages: str, threads: int, hybrid_below: float
) -> tuple[EngineResult, int, float | None]:
    tess = _engine("tesseract", languages, threads)
    first = tess.read(image)
    best, turned = first, 0
    conf = first.confidence()
    sideways = _sideways(first)
    if conf < 0.6 or first.word_count() < 8 or sideways:
        deg, certainty = tess.orientation(image)
        if deg and certainty >= 2.0:
            k = deg // 90
            again = tess.read(np.ascontiguousarray(np.rot90(image, k)))
            # Words read up or down the image have upright boxes that the layer can't place,
            # so a sideways first reading always gives way to the turned one.
            better = again.confidence() * again.word_count() > conf * first.word_count()
            if again.word_count() and (sideways or better):
                best, turned = again, deg
    tess_conf = best.confidence()
    if (tess_conf < hybrid_below and best.word_count() > 0) or best.word_count() == 0:
        try:
            paddle = _engine("paddle", "", threads)
            view = np.ascontiguousarray(np.rot90(image, turned // 90)) if turned else image
            other = paddle.read(view)
            if other.word_count():
                best = other
        except OcrUnavailable as exc:
            log.info("PaddleOCR unavailable: %s", exc)
    if turned:
        best = EngineResult(_turn_back(best.lines, turned // 90, image.shape), best.engine)
    return best, turned, tess_conf


def picture_regions(
    image: np.ndarray, lines: list[OcrLine], min_share: float = 0.02
) -> list[tuple[float, float, float, float]]:
    """Boxes (image pixels) of inked areas that no word covers: likely pictures or charts.

    Works on a quarter-size grey image: dark pixels, minus the (grown) word boxes, closed into
    blobs. A blob counts when its box covers at least `min_share` of the page, is not a thin
    rule, and at least 8% of it is ink.
    """
    import cv2

    small = cv2.resize(
        image, (image.shape[1] // 4, image.shape[0] // 4), interpolation=cv2.INTER_AREA
    )
    grey = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
    ink = (grey < 160).astype(np.uint8)
    for ln in lines:
        for w in ln.words:
            xs = [p[0] / 4 for p in w.quad]
            ys = [p[1] / 4 for p in w.quad]
            pad = max(2, int((max(ys) - min(ys)) * 0.4))
            x0, x1 = max(0, int(min(xs)) - pad), int(max(xs)) + pad
            y0, y1 = max(0, int(min(ys)) - pad), int(max(ys)) + pad
            ink[y0:y1, x0:x1] = 0
    # close gaps up to about 0.8 inch, so the bars of a chart join into one blob
    blobs = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((61, 61), np.uint8))
    n, _, stats, _ = cv2.connectedComponentsWithStats(blobs, connectivity=8)
    page = ink.shape[0] * ink.shape[1]
    out = []
    for i in range(1, n):
        x, y, bw, bh, _area = (int(v) for v in stats[i])
        if bw * bh < min_share * page or min(bw, bh) < 0.05 * min(ink.shape):
            continue
        if ink[y : y + bh, x : x + bw].mean() < 0.08:  # a frame or form lines, not a picture
            continue
        out.append((x * 4.0, y * 4.0, (x + bw) * 4.0, (y + bh) * 4.0))
    return out


_LANG_MODELS = {"en": "eng", "es": "spa", "fr": "fra", "de": "deu", "it": "ita", "pt": "por"}
OCR_LANG_CODES = {model: code for code, model in _LANG_MODELS.items()}


def _pick_language(image: np.ndarray, languages: str, threads: int) -> str:
    """The one Tesseract language of the file, from a first reading with all of them.

    Returns "" when the page has too little text to tell; the next page tries again.
    """
    from a11y_engine.pdf.language import guess_between, guess_language

    first = _engine("tesseract", languages, threads).read(image)
    text = " ".join(w.text for ln in first.lines for w in ln.words)
    codes = [OCR_LANG_CODES[m] for m in languages.split("+") if m in OCR_LANG_CODES]
    guess = guess_language(text) or guess_between(text, codes)
    if guess is None:
        return ""
    model = _LANG_MODELS.get(guess.code, "")
    return model if model in languages.split("+") else languages


def _drop_on_text(pt: PageText, scan: PageScan, matrix: tuple[float, ...]) -> int:
    """Remove words that lie on the page's own visible text."""
    if not scan.text_boxes:
        return 0
    dropped = 0
    for ln in pt.lines:
        keep = []
        for w in ln.words:
            xs = [matrix[0] * x + matrix[2] * y + matrix[4] for x, y in w.quad]
            ys = [matrix[1] * x + matrix[3] * y + matrix[5] for x, y in w.quad]
            box = (min(xs), min(ys), max(xs), max(ys))
            area = max((box[2] - box[0]) * (box[3] - box[1]), 1e-6)
            covered = 0.0
            for b in scan.text_boxes:
                ix = min(box[2], b[2]) - max(box[0], b[0])
                iy = min(box[3], b[3]) - max(box[1], b[1])
                if ix > 0 and iy > 0:
                    covered += ix * iy
            if covered / area > 0.3:
                dropped += 1
            else:
                keep.append(w)
        ln.words = keep
    return dropped


def add_ocr_layer(
    src: Path,
    dst: Path,
    languages: str = "eng+spa",
    threads: int = 3,
    hybrid_below: float = 0.92,
    budget_s: float = 420.0,
) -> OcrReport:
    """Read the scanned pages of `src`; write `dst` with the text layer when any page got one."""
    t0 = time.perf_counter()
    report = OcrReport()
    scans = scan_file(src)
    report.scanner_layers = [s.index for s in scans if s.kind == "scan_with_layer"]
    report.partly_scanned = [s.index for s in scans if s.kind == "partly_scanned"]
    todo = [s for s in scans if s.needs_ocr]
    report.scanned = [s.index for s in todo]
    if not todo:
        return report
    try:
        _engine("tesseract", languages, threads)
    except OcrUnavailable as exc:
        report.unavailable = str(exc)
        report.not_read = {s.index: "OCR is not installed" for s in todo}
        return report
    texts: list[PageText] = []
    chosen = languages if "+" not in languages else ""
    with pikepdf.open(src) as pdf:
        for scan in todo:
            if time.perf_counter() - t0 > budget_s:
                report.not_read[scan.index] = "time budget used up; split the file"
                continue
            t1 = time.perf_counter()
            try:
                image, scale = _render(src, scan.index)
                if not chosen:
                    chosen = _pick_language(image, languages, threads)
                result, turned, tess_conf = _read_page(
                    image, chosen or languages, threads, hybrid_below
                )
            except Exception as exc:  # a page the renderer or an engine can't take
                report.not_read[scan.index] = f"could not be read ({type(exc).__name__})"
                continue
            drop_rules(result.lines)
            pt = PageText(scan.index, scale, result.lines)
            dropped = _drop_on_text(pt, scan, page_matrix(pdf.pages[scan.index], scale))
            words = pt.words()
            if not words:
                report.not_read[scan.index] = "no text found on the scan"
                continue
            confs = [w.confidence for w in words if w.text.strip()]
            page = OcrPage(
                index=scan.index,
                engine=result.engine,
                words=len(words),
                confidence=round(EngineResult(pt.lines, result.engine).confidence(), 3),
                low_share=round(sum(c < LOW_WORD for c in confs) / max(len(confs), 1), 3),
                turned=turned,
                seconds=round(time.perf_counter() - t1, 2),
                dropped_on_text=dropped,
                tesseract_confidence=round(tess_conf, 3) if tess_conf is not None else None,
            )
            page.uncertain = (
                page.confidence < UNCERTAIN_PAGE or page.low_share > UNCERTAIN_LOW_SHARE
            )
            m = page_matrix(pdf.pages[scan.index], scale)
            for x0, y0, x1, y1 in picture_regions(image, pt.lines):
                xs = [m[0] * x + m[2] * y + m[4] for x, y in ((x0, y0), (x1, y1))]
                ys = [m[1] * x + m[3] * y + m[5] for x, y in ((x0, y0), (x1, y1))]
                page.pictures.append(
                    (round(min(xs), 1), round(min(ys), 1), round(max(xs), 1), round(max(ys), 1))
                )
            texts.append(pt)
            report.read.append(page)
    release_engines()
    written = add_text_layer(src, dst, texts) if texts else {}
    report.read = [p for p in report.read if p.index in written]
    for p in report.read:
        p.word_confidences = [round(c, 3) for c in written[p.index]]
    report.texts = [t for t in texts if t.index in written]
    report.seconds = round(time.perf_counter() - t0, 2)
    return report
