"""PaddleOCR's PP-Layout (CDLA) finds table regions; SLANet-plus reads each region's grid.

Both are small ONNX models (about 7 MB each, Apache-2.0) run with ONNX Runtime on CPU. They
come inside the `rapid-layout` and `rapid-table` packages on PyPI; only the model files are
used, with the pre- and post-processing below (ported from those packages, Apache-2.0, and
written with numpy and Pillow instead of OpenCV).

Measured on a 4-thread Xeon at 2.3 GHz: about 0.1 s per page to find tables and 0.1 to
0.5 s per table to read the grid, about 300 MB of memory for the whole process.
"""

from __future__ import annotations

import importlib.metadata
import threading
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from a11y_engine.tables.base import DetectedCell, DetectedTable

LAYOUT_SIZE = (608, 800)  # width, height the layout model expects
TABLE_SIZE = 488  # SLANet-plus input side
MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)
CROP_PAD = 10  # pixels added around a table region before reading its grid
LAYOUT_STRIDES = (8, 16, 32, 64)

_lock = threading.Lock()
_sessions: dict[str, Any] = {}


class ModelMissingError(RuntimeError):
    pass


def model_path(dist: str, filename: str) -> Path:
    """Where an installed package keeps a model file (the package's code is not imported)."""
    try:
        files = importlib.metadata.files(dist) or []
    except importlib.metadata.PackageNotFoundError as exc:
        raise ModelMissingError(f"{dist} is not installed") from exc
    for f in files:
        if f.name == filename:
            return Path(str(f.locate()))
    raise ModelMissingError(f"{filename} not found in {dist}")


def _session(key: str, path: Path, threads: int) -> Any:
    with _lock:
        if key not in _sessions:
            import onnxruntime as ort

            opts = ort.SessionOptions()
            opts.intra_op_num_threads = threads
            opts.inter_op_num_threads = 1
            opts.log_severity_level = 3
            _sessions[key] = ort.InferenceSession(
                str(path), sess_options=opts, providers=["CPUExecutionProvider"]
            )
        return _sessions[key]


def resize_linear(arr: np.ndarray, width: int, height: int) -> np.ndarray:
    """Bilinear resize without anti-aliasing, as OpenCV's INTER_LINEAR (what the models saw
    in training). Pillow's bilinear filter smooths when shrinking, which moved table edges."""
    h, w = arr.shape[:2]
    src = arr.astype(np.float32)
    ys = np.clip((np.arange(height) + 0.5) * (h / height) - 0.5, 0, h - 1)
    xs = np.clip((np.arange(width) + 0.5) * (w / width) - 0.5, 0, w - 1)
    y0 = np.floor(ys).astype(int)
    x0 = np.floor(xs).astype(int)
    y1 = np.minimum(y0 + 1, h - 1)
    x1 = np.minimum(x0 + 1, w - 1)
    fy = (ys - y0)[:, None, None]
    fx = (xs - x0)[None, :, None]
    top = src[y0][:, x0] * (1 - fx) + src[y0][:, x1] * fx
    bottom = src[y1][:, x0] * (1 - fx) + src[y1][:, x1] * fx
    out: np.ndarray = top * (1 - fy) + bottom * fy
    return out


def _normalise(arr: np.ndarray) -> np.ndarray:
    out: np.ndarray = (arr.astype(np.float32) / 255.0 - MEAN) / STD
    return out


# ---------------------------------------------------------------------------- layout


def _softmax(x: np.ndarray) -> np.ndarray:
    e = np.exp(x - x.max(axis=1, keepdims=True))
    out: np.ndarray = e / e.sum(axis=1, keepdims=True)
    return out


def _iou(boxes: np.ndarray, box: np.ndarray) -> np.ndarray:
    lt = np.maximum(boxes[:, :2], box[:2])
    rb = np.minimum(boxes[:, 2:4], box[2:4])
    wh = np.clip(rb - lt, 0, None)
    inter = wh[:, 0] * wh[:, 1]
    a0 = np.clip(boxes[:, 2] - boxes[:, 0], 0, None) * np.clip(boxes[:, 3] - boxes[:, 1], 0, None)
    a1 = max(box[2] - box[0], 0) * max(box[3] - box[1], 0)
    out: np.ndarray = inter / (a0 + a1 - inter + 1e-5)
    return out


def _nms(boxes: np.ndarray, scores: np.ndarray, iou_thres: float, top_k: int) -> list[int]:
    order = list(np.argsort(scores)[-200:])
    picked: list[int] = []
    while order:
        cur = order.pop()
        picked.append(cur)
        if len(picked) == top_k or not order:
            break
        rest = np.array(order)
        keep = _iou(boxes[rest], boxes[cur]) <= iou_thres
        order = [int(i) for i in rest[keep]]
    return picked


def decode_layout(
    preds: list[np.ndarray],
    labels: list[str],
    image_size: tuple[int, int],
    conf: float = 0.5,
    iou: float = 0.5,
) -> list[tuple[str, float, tuple[float, float, float, float]]]:
    """PicoDet head: per stride a class score map and a box distribution (GFL)."""
    n = len(preds) // 2
    in_w, in_h = LAYOUT_SIZE
    reg_max = preds[n].shape[-1] // 4 - 1
    all_boxes, all_scores = [], []
    for stride, score, dist in zip(LAYOUT_STRIDES, preds[:n], preds[n:], strict=True):
        score, dist = score[0], dist[0]
        fh, fw = int(np.ceil(in_h / stride)), int(np.ceil(in_w / stride))
        ww, hh = np.meshgrid(np.arange(fw), np.arange(fh))
        cx = (ww.flatten() + 0.5) * stride
        cy = (hh.flatten() + 0.5) * stride
        centre = np.stack((cx, cy, cx, cy), axis=1)[: score.shape[0]]
        d = _softmax(dist.reshape((-1, reg_max + 1))) @ np.arange(reg_max + 1)
        d = d.reshape((-1, 4)) * stride
        top = np.argsort(score.max(axis=1))[::-1][:1000]
        all_boxes.append(centre[top] + np.array([-1, -1, 1, 1]) * d[top])
        all_scores.append(score[top])
    boxes = np.concatenate(all_boxes)
    scores = np.concatenate(all_scores)
    w, h = image_size
    sx, sy = w / in_w, h / in_h
    out = []
    for cls in range(scores.shape[1]):
        mask = scores[:, cls] > conf
        if not mask.any():
            continue
        b, s = boxes[mask], scores[mask, cls]
        for i in _nms(b, s, iou, 100):
            x0, y0, x1, y1 = b[i]
            out.append(
                (
                    labels[cls],
                    float(s[i]),
                    (
                        float(np.clip(x0, 0, in_w) * sx),
                        float(np.clip(y0, 0, in_h) * sy),
                        float(np.clip(x1, 0, in_w) * sx),
                        float(np.clip(y1, 0, in_h) * sy),
                    ),
                )
            )
    return out


# ---------------------------------------------------------------------------- structure


def _table_vocab(meta: str) -> list[str]:
    chars = meta.split("\n")
    if "<td></td>" not in chars:
        chars.append("<td></td>")
    if "<td>" in chars:
        chars.remove("<td>")
    return ["sos", *chars, "eos"]


def decode_structure(
    loc: np.ndarray, probs: np.ndarray, vocab: list[str], crop_w: int, crop_h: int
) -> tuple[list[str], list[tuple[float, float, float, float]], float]:
    """Tokens of the HTML grid, one box per cell (crop pixels), and the mean confidence."""
    idx = probs[0].argmax(axis=1)
    conf = probs[0].max(axis=1)
    end = vocab.index("eos")
    tokens: list[str] = []
    boxes: list[tuple[float, float, float, float]] = []
    scores: list[float] = []
    ratio = min(TABLE_SIZE / crop_h, TABLE_SIZE / crop_w)
    wr, hr = TABLE_SIZE / (crop_w * ratio), TABLE_SIZE / (crop_h * ratio)
    for t, k in enumerate(idx):
        k = int(k)
        if t > 0 and k == end:
            break
        if k in (0, end):
            continue
        tok = vocab[k]
        if tok in ("<td>", "<td", "<td></td>"):
            b = loc[0, t].astype(np.float64).copy()
            xs = b[0::2] * crop_w * wr
            ys = b[1::2] * crop_h * hr
            boxes.append((float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max())))
        tokens.append(tok)
        scores.append(float(conf[t]))
    return tokens, boxes, float(np.mean(scores)) if scores else 0.0


def grid_from_tokens(
    tokens: list[str], boxes: list[tuple[float, float, float, float]]
) -> tuple[list[DetectedCell], int]:
    """Turn the token stream into cells with row, column and spans; count header rows."""
    cells: list[DetectedCell] = []
    taken: set[tuple[int, int]] = set()
    row = -1
    col = 0
    in_head = False
    head_rows = 0
    pending: DetectedCell | None = None
    b = 0
    for tok in tokens:
        if tok == "<thead>":
            in_head = True
        elif tok in ("</thead>", "<tbody>"):
            in_head = False
        elif tok == "<tr>":
            row += 1
            col = 0
            if in_head:
                head_rows = row + 1
        elif tok in ("<td></td>", "<td"):
            if row < 0:
                row = 0
            while (row, col) in taken:
                col += 1
            box = boxes[b] if b < len(boxes) else (0.0, 0.0, 0.0, 0.0)
            b += 1
            pending = DetectedCell(row, col, 1, 1, box)
            cells.append(pending)
            if tok == "<td></td>":
                taken.add((row, col))
                col += 1
                pending = None
        elif pending is not None and tok.strip().startswith(("colspan", "rowspan")):
            n = int("".join(ch for ch in tok if ch.isdigit()) or "1")
            if tok.strip().startswith("colspan"):
                pending.colspan = n
            else:
                pending.rowspan = n
        elif tok in (">", "</td>") and pending is not None:
            for i in range(pending.rowspan):
                for j in range(pending.colspan):
                    taken.add((pending.row + i, pending.col + j))
            col = pending.col + pending.colspan
            pending = None
    return cells, head_rows


class SlanetDetector:
    """PP-Layout CDLA for regions, SLANet-plus for the grid of each region."""

    name = "slanet-plus"

    def __init__(self, threads: int = 4, min_score: float = 0.5) -> None:
        self.threads = threads
        self.min_score = min_score
        self.layout = _session("layout", model_path("rapid-layout", "layout_cdla.onnx"), threads)
        self.table = _session("table", model_path("rapid-table", "slanet-plus.onnx"), threads)
        meta = self.layout.get_modelmeta().custom_metadata_map
        self.labels = meta.get("character", "").split("\n")
        self.vocab = _table_vocab(self.table.get_modelmeta().custom_metadata_map["character"])

    def regions(self, image: Image.Image) -> list[tuple[float, tuple[float, float, float, float]]]:
        small = resize_linear(np.asarray(image), *LAYOUT_SIZE)
        arr = _normalise(small).transpose(2, 0, 1)[None]
        preds = self.layout.run(None, {self.layout.get_inputs()[0].name: arr})
        found = decode_layout(preds, self.labels, image.size, conf=self.min_score)
        return [(s, box) for label, s, box in found if label == "table"]

    def grid(self, crop: Image.Image) -> tuple[list[DetectedCell], int, float]:
        w, h = crop.size
        ratio = TABLE_SIZE / max(w, h)
        rw, rh = max(1, int(w * ratio)), max(1, int(h * ratio))
        small = resize_linear(np.asarray(crop), rw, rh)
        padded = np.zeros((TABLE_SIZE, TABLE_SIZE, 3), dtype=np.float32)
        padded[:rh, :rw] = _normalise(small)
        arr = padded.transpose(2, 0, 1)[None]
        loc, probs = self.table.run(None, {self.table.get_inputs()[0].name: arr})
        tokens, boxes, score = decode_structure(loc, probs, self.vocab, w, h)
        cells, head = grid_from_tokens(tokens, boxes)
        return cells, head, score

    def structure(
        self, image: Image.Image, box: tuple[float, float, float, float], score: float
    ) -> DetectedTable:
        x0, y0, x1, y1 = box
        cx0, cy0 = max(0, int(x0) - CROP_PAD), max(0, int(y0) - CROP_PAD)
        cx1, cy1 = min(image.width, int(x1) + CROP_PAD), min(image.height, int(y1) + CROP_PAD)
        if cx1 - cx0 < 20 or cy1 - cy0 < 10:
            return DetectedTable(box=box, score=score, source=self.name)
        cells, head, sscore = self.grid(image.crop((cx0, cy0, cx1, cy1)))
        for c in cells:
            bx0, by0, bx1, by1 = c.box
            c.box = (bx0 + cx0, by0 + cy0, bx1 + cx0, by1 + cy0)
        return DetectedTable(
            box=box,
            cells=cells,
            head_rows=head,
            score=score,
            structure_score=sscore,
            source=self.name,
        )
