"""OCR on CPU: Tesseract first, PaddleOCR (PP-OCRv5) when Tesseract is unsure (ADR 16).

Both read a page image (RGB, uint8) and return lines of words with four corners in that
image's pixels and a confidence from 0 to 1. Neither needs a GPU or the internet at run time:
the model files are fetched once with `a11y-engine fetch-ocr-models DIR` and read from
A11Y_OCR_MODELS_DIR.

- Tesseract 5 (LSTM, tessdata_fast, Apache-2.0) through tesserocr: the most accurate on typed
  and printed documents in our tests, and the lightest (about 0.5 GB, 1.5 s a page).
- PaddleOCR PP-OCRv3 mobile detection with the PP-OCRv5 Latin recognizer (Apache-2.0, ONNX
  through RapidOCR's runner): far better on noisy faxes and forms, which is exactly where
  Tesseract's confidence drops, so the hybrid runs it only on those pages.
"""

from __future__ import annotations

import hashlib
import logging
import os
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from a11y_engine.ocr.layer import OcrLine, OcrWord

log = logging.getLogger(__name__)

# (file in the models folder, URL, SHA-256). Tesseract's files are the 4.1.0 release of
# tessdata_fast (as accurate as tessdata_best on our scans, at half the time); the PaddleOCR
# files are an ONNX export of the official models, pinned to one revision of the Hugging Face
# repository.
_TESS = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0"
_PADDLE = (
    "https://huggingface.co/monkt/paddleocr-onnx/resolve/7b02d0a30a07ba2b92ad1ff5a8941ae2c633de65"
)
MODEL_FILES: tuple[tuple[str, str, str], ...] = (
    (
        "tessdata/eng.traineddata",
        f"{_TESS}/eng.traineddata",
        "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2",
    ),
    (
        "tessdata/spa.traineddata",
        f"{_TESS}/spa.traineddata",
        "6f2e04d02774a18f01bed44b1111f2cd7f3ba7ac9dc4373cd3f898a40ea6b464",
    ),
    (
        "tessdata/osd.traineddata",
        f"{_TESS}/osd.traineddata",
        "9cf5d576fcc47564f11265841e5ca839001e7e6f38ff7f7aacf46d15a96b00ff",
    ),
    (
        "paddle/det.onnx",
        f"{_PADDLE}/detection/v3/det.onnx",
        "ee40e80071ba3a320d4efda75f3e22047a7d049e9bf7bcaaf9daea23fc21b935",
    ),
    (
        "paddle/rec_latin.onnx",
        f"{_PADDLE}/languages/latin/rec.onnx",
        "614ffc2d6d3902d360fad7f1b0dd455ee45e877069d14c4e51a99dc4ef144409",
    ),
    (
        "paddle/dict_latin.txt",
        f"{_PADDLE}/languages/latin/dict.txt",
        "3c0a8a79b612653c25f765271714f71281e4e955962c153e272b7b8c1d2b13ff",
    ),
)


class OcrUnavailable(RuntimeError):
    """The OCR packages or model files are missing; the caller says so and skips OCR."""


def models_dir() -> Path | None:
    raw = os.environ.get("A11Y_OCR_MODELS_DIR", "").strip()
    return Path(raw) if raw else None


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


DOWNLOAD_TRIES = 5


def _download(url: str, dest: Path) -> None:
    """Fetch one file; ask again after 2, 4, 8 and 16 s while the server is busy or unreachable."""
    for attempt in range(1, DOWNLOAD_TRIES + 1):
        try:
            with urllib.request.urlopen(url, timeout=120) as resp, dest.open("wb") as fh:  # noqa: S310
                while chunk := resp.read(1 << 20):
                    fh.write(chunk)
            return
        except OSError as e:  # URLError, HTTPError, timeouts and dropped connections
            refused = isinstance(e, urllib.error.HTTPError) and e.code < 500 and e.code != 429
            if refused or attempt == DOWNLOAD_TRIES:
                raise
            time.sleep(2**attempt)


def fetch_models(out: Path) -> Path:
    """Download the OCR model files (about 60 MB) into `out`, checking each checksum."""
    for name, url, digest in MODEL_FILES:
        dest = out / name
        if dest.exists() and _sha256(dest) == digest:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".part")
        _download(url, tmp)
        if _sha256(tmp) != digest:
            tmp.unlink()
            raise RuntimeError(f"checksum mismatch for {name}")
        tmp.replace(dest)
    return out


def _need(where: Path | None, *names: str) -> Path:
    if where is None:
        raise OcrUnavailable("A11Y_OCR_MODELS_DIR is not set")
    for n in names:
        if not (where / n).is_file():
            raise OcrUnavailable(f"OCR model file missing: {n}")
    return where


@dataclass
class EngineResult:
    lines: list[OcrLine]
    engine: str

    def confidence(self) -> float:
        """Mean word confidence, weighted by word length; words of one character don't count."""
        words = [w for ln in self.lines for w in ln.words if len(w.text.strip()) >= 2]
        n = sum(len(w.text.strip()) for w in words)
        if not n:
            return 0.0
        return sum(w.confidence * len(w.text.strip()) for w in words) / n

    def word_count(self) -> int:
        return sum(len(ln.words) for ln in self.lines)


class OcrEngine(Protocol):
    name: str

    def read(self, image: np.ndarray) -> EngineResult: ...


Quad = tuple[tuple[float, float], tuple[float, float], tuple[float, float], tuple[float, float]]


def _box_quad(x0: float, y0: float, x1: float, y1: float) -> Quad:
    return ((x0, y0), (x1, y0), (x1, y1), (x0, y1))


def _word_quad(
    box: tuple[int, int, int, int],
    base: tuple[tuple[int, int], tuple[int, int]] | None,
    row: tuple[float, float],
) -> Quad:
    """Corners of a word along its line's baseline, from the descender line up a row height.

    Every word of a line then gets the same height and slant, so a skewed scan gives a
    slanted but consistent text layer, and the structure step sees one size per line.
    """
    x0, y0, x1, y1 = (float(v) for v in box)
    height, descender = row
    if base is None or height <= 0 or base[1][0] == base[0][0]:
        return _box_quad(x0, y0, x1, y1)
    (bx0, by0), (bx1, by1) = base
    slope = (by1 - by0) / (bx1 - bx0)
    if abs(slope) > 0.2:  # not a usable baseline
        return _box_quad(x0, y0, x1, y1)
    drop = -descender if descender < 0 else 0.0

    def bottom(x: float) -> tuple[float, float]:
        return (x, by0 + slope * (x - bx0) + drop)

    norm = (1 + slope * slope) ** 0.5
    up = (slope / norm * height, -1 / norm * height)  # perpendicular to the baseline, upwards
    bl, br = bottom(x0), bottom(x1)
    return ((bl[0] + up[0], bl[1] + up[1]), (br[0] + up[0], br[1] + up[1]), br, bl)


class TesseractEngine:
    name = "tesseract"

    def __init__(self, where: Path | None, languages: str = "eng+spa") -> None:
        try:
            import tesserocr
        except ImportError as exc:  # pragma: no cover - a dependency of the engine
            raise OcrUnavailable("tesserocr is not installed") from exc
        langs = [lang for lang in languages.split("+") if lang]
        base = _need(where, *(f"tessdata/{lang}.traineddata" for lang in langs))
        self._t = tesserocr
        self._api = tesserocr.PyTessBaseAPI(
            path=str(base / "tessdata"),
            lang="+".join(langs),
            psm=tesserocr.PSM.AUTO,
            oem=tesserocr.OEM.LSTM_ONLY,
        )
        self._osd: Any = None
        self._base = base
        self._lock = threading.Lock()

    def read(self, image: np.ndarray) -> EngineResult:
        from PIL import Image

        t = self._t
        with self._lock:
            self._api.SetImage(Image.fromarray(image))
            self._api.Recognize()
            lines: list[OcrLine] = []
            it = self._api.GetIterator()
            line = OcrLine()
            base: tuple[tuple[int, int], tuple[int, int]] | None = None
            row = (0.0, 0.0)
            for w in t.iterate_level(it, t.RIL.WORD):
                if w.IsAtBeginningOf(t.RIL.TEXTLINE):
                    if line.words:
                        lines.append(line)
                    line = OcrLine()
                    base = w.Baseline(t.RIL.TEXTLINE) or None
                    attrs = w.RowAttributes() or {}
                    row = (float(attrs.get("row_height", 0.0)), float(attrs.get("descenders", 0.0)))
                    line.height = row[0] or None
                text = w.GetUTF8Text(t.RIL.WORD)
                box = w.BoundingBox(t.RIL.WORD)
                if not text or not text.strip() or not box:
                    continue
                conf = max(0.0, w.Confidence(t.RIL.WORD)) / 100
                line.words.append(OcrWord(text.strip(), _word_quad(box, base, row), conf))
            if line.words:
                lines.append(line)
        return EngineResult(lines, self.name)

    def close(self) -> None:
        """Free Tesseract's memory now rather than whenever the object is collected."""
        with self._lock:
            for api in (self._api, self._osd):
                if api is not None:
                    api.End()
            self._osd = None

    def orientation(self, image: np.ndarray) -> tuple[int, float]:
        """Degrees to turn the image clockwise so the text stands upright, and the certainty."""
        from PIL import Image

        t = self._t
        with self._lock:
            if self._osd is None:
                _need(self._base, "tessdata/osd.traineddata")
                self._osd = t.PyTessBaseAPI(
                    path=str(self._base / "tessdata"), lang="osd", psm=t.PSM.OSD_ONLY
                )
            self._osd.SetImage(Image.fromarray(image))
            got = self._osd.DetectOrientationScript()
        if not got:
            return 0, 0.0
        return int(got.get("orient_deg", 0)) % 360, float(got.get("orient_conf", 0.0))


class PaddleEngine:
    name = "paddleocr"

    def __init__(self, where: Path | None, threads: int = 3) -> None:
        base = _need(where, "paddle/det.onnx", "paddle/rec_latin.onnx", "paddle/dict_latin.txt")
        try:
            from rapidocr_onnxruntime import RapidOCR
        except ImportError as exc:  # pragma: no cover - a dependency of the engine
            raise OcrUnavailable("rapidocr_onnxruntime is not installed") from exc
        self._ocr = RapidOCR(
            det_model_path=str(base / "paddle/det.onnx"),
            rec_model_path=str(base / "paddle/rec_latin.onnx"),
            rec_keys_path=str(base / "paddle/dict_latin.txt"),
            intra_op_num_threads=threads,
            inter_op_num_threads=1,
        )
        self._lock = threading.Lock()

    def read(self, image: np.ndarray) -> EngineResult:
        with self._lock:
            res, _ = self._ocr(np.ascontiguousarray(image[:, :, ::-1]), return_word_box=True)
        lines: list[OcrLine] = []
        for r in res or []:
            line = OcrLine()
            if len(r) >= 6 and r[3]:
                cur: list[tuple[str, Any, float]] = []
                for ch, box, conf in [*zip(r[4], r[3], r[5], strict=False), (" ", None, 0.0)]:
                    if ch.strip():
                        cur.append((ch, box, float(conf)))
                        continue
                    if cur:
                        xs = [p[0] for _, b, _ in cur for p in b]
                        ys = [p[1] for _, b, _ in cur for p in b]
                        line.words.append(
                            OcrWord(
                                "".join(c for c, _, _ in cur),
                                _box_quad(min(xs), min(ys), max(xs), max(ys)),
                                min(c for _, _, c in cur),
                            )
                        )
                    cur = []
            else:
                xs = [p[0] for p in r[0]]
                ys = [p[1] for p in r[0]]
                line.words.append(
                    OcrWord(str(r[1]), _box_quad(min(xs), min(ys), max(xs), max(ys)), float(r[2]))
                )
            if line.words:
                lines.append(line)
        return EngineResult(lines, self.name)

    def close(self) -> None:
        self._ocr = None
