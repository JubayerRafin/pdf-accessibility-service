"""Docling (IBM, MIT license) as the table reader: its layout model finds the tables and
TableFormer (fast mode) reads rows, columns, spans and which cells are column headers.

It runs on CPU with PyTorch. It reads a whole file rather than one rendered page, so it
implements `DocumentTableReader`. Pages are converted in small runs so memory stays flat on
long files, and a time budget hands the rest of a long file to the light page detector.

Models: the layout model (docling-project/docling-layout-heron) and TableFormer
(docling-project/docling-models), both from Hugging Face. The image fetches them at build
time into `A11Y_TABLE_MODELS_DIR`; without that folder Docling downloads them on first use.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path
from typing import Any

from a11y_engine.tables.base import Box, DetectedCell, DetectedTable

log = logging.getLogger(__name__)

NAME = "docling-fast"
RUN = 8  # pages per conversion: bounds memory on long files
MIN_TABLE_CONFIDENCE = 0.5  # layout confidence under which a region is not read as a table

_lock = threading.Lock()
_converters: dict[tuple[str, int], Any] = {}


def models_dir() -> Path | None:
    raw = os.environ.get("A11Y_TABLE_MODELS_DIR", "").strip()
    return Path(raw) if raw else None


def fetch_models(out: Path) -> Path:
    """Download the two models Docling needs for tables (about 500 MB) into `out`."""
    from docling.datamodel.pipeline_options import LayoutObjectDetectionOptions
    from docling.models.stages.table_structure.table_structure_model import TableStructureModel
    from docling.models.utils.hf_model_download import download_hf_model

    out.mkdir(parents=True, exist_ok=True)
    spec = LayoutObjectDetectionOptions().model_spec
    download_hf_model(
        repo_id=spec.repo_id,
        revision=spec.revision,
        local_dir=out / spec.repo_id.replace("/", "--"),
    )
    TableStructureModel.download_models(local_dir=out / TableStructureModel._model_repo_folder)
    return out


def _converter(threads: int) -> Any:
    from docling.datamodel.accelerator_options import AcceleratorOptions
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import (
        PdfPipelineOptions,
        TableFormerMode,
        TableStructureOptions,
    )
    from docling.document_converter import DocumentConverter, PdfFormatOption

    where = models_dir()
    key = (str(where or ""), threads)
    with _lock:
        if key in _converters:
            return _converters[key]
        try:
            import torch

            torch.set_num_threads(threads)
        except Exception as exc:  # pragma: no cover - torch is a Docling dependency
            log.info("could not set PyTorch threads (%s)", type(exc).__name__)
        opts = PdfPipelineOptions(
            do_ocr=False,
            do_table_structure=True,
            do_code_enrichment=False,
            do_formula_enrichment=False,
            do_picture_classification=False,
            do_picture_description=False,
            generate_page_images=False,
            generate_picture_images=False,
            artifacts_path=str(where) if where else None,
        )
        opts.table_structure_options = TableStructureOptions(
            mode=TableFormerMode.FAST, do_cell_matching=True
        )
        opts.accelerator_options = AcceleratorOptions(num_threads=threads, device="cpu")
        conv = DocumentConverter(
            format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)}
        )
        conv.initialize_pipeline(InputFormat.PDF)
        _converters[key] = conv
        return conv


def _runs(pages: list[int], size: int) -> list[list[int]]:
    """Consecutive page indexes grouped into runs of at most `size`."""
    out: list[list[int]] = []
    for p in sorted(pages):
        if out and p == out[-1][-1] + 1 and len(out[-1]) < size:
            out[-1].append(p)
        else:
            out.append([p])
    return out


def _overlap(a: Box, b: Box) -> float:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return w * h / small if small > 0 else 0.0


class DoclingReader:
    """Reads the tables of a file with Docling's fast mode on CPU."""

    name = NAME

    def __init__(self, threads: int = 4) -> None:
        self.threads = threads
        self._conv = _converter(threads)  # fails here when Docling or its models are missing

    def read(
        self, path: str, pages: list[int], frames: dict[int, tuple[float, float]], budget_s: float
    ) -> tuple[dict[int, list[DetectedTable]], list[int]]:
        found: dict[int, list[DetectedTable]] = {}
        left: list[int] = []
        start = time.perf_counter()
        for run in _runs(pages, RUN):
            if time.perf_counter() - start > budget_s:
                left.extend(run)
                continue
            try:
                res = self._conv.convert(
                    path, page_range=(run[0] + 1, run[-1] + 1), raises_on_error=True
                )
            except Exception as exc:
                log.info("pages %d-%d: Docling failed (%s)", run[0], run[-1], type(exc).__name__)
                left.extend(run)
                continue
            for index, tables in self._tables(res, set(run), frames).items():
                found[index] = tables
            for p in run:
                found.setdefault(p, [])
        return found, left

    def _tables(
        self, res: Any, run: set[int], frames: dict[int, tuple[float, float]]
    ) -> dict[int, list[DetectedTable]]:
        doc = res.document
        confidence: dict[int, list[tuple[Box, float]]] = {}
        for pg in res.pages:
            layout = pg.predictions.layout if pg.predictions else None
            if not layout or pg.size is None:
                continue
            for cl in layout.clusters:
                if str(cl.label).lower() in ("table", "document_index"):
                    b = cl.bbox.to_bottom_left_origin(pg.size.height)
                    confidence.setdefault(pg.page_no, []).append(
                        ((b.l, b.b, b.r, b.t), float(cl.confidence))
                    )
        out: dict[int, list[DetectedTable]] = {}
        for tb in doc.tables:
            if not tb.prov:
                continue
            prov = tb.prov[0]
            index = prov.page_no - 1
            if index not in run or index not in frames:
                continue
            height = doc.pages[prov.page_no].size.height
            off_x, top = frames[index]

            def to_pdf(
                bbox: Any, height: float = height, off_x: float = off_x, top: float = top
            ) -> Box:
                b = bbox.to_bottom_left_origin(height)
                # Docling measures from the crop box's lower-left corner; the layout step
                # measures from the media box's: shift by the crop box's offset
                low = top - height
                return (off_x + b.l, low + b.b, off_x + b.r, low + b.t)

            box = to_pdf(prov.bbox)
            raw = _raw(prov.bbox, height)
            score = max(
                (c for b, c in confidence.get(prov.page_no, []) if _overlap(b, raw) >= 0.8),
                default=0.0,
            )
            if score and score < MIN_TABLE_CONFIDENCE:
                continue
            cells = []
            for c in tb.data.table_cells:
                if c.bbox is None:
                    continue
                cells.append(
                    DetectedCell(
                        row=c.start_row_offset_idx,
                        col=c.start_col_offset_idx,
                        rowspan=max(1, c.end_row_offset_idx - c.start_row_offset_idx),
                        colspan=max(1, c.end_col_offset_idx - c.start_col_offset_idx),
                        box=to_pdf(c.bbox),
                        header="column" if c.column_header else "",
                    )
                )
            if not cells:
                continue
            out.setdefault(index, []).append(
                DetectedTable(
                    box=box,
                    cells=cells,
                    head_rows=_head_rows(cells),
                    score=score or 1.0,
                    structure_score=score or 1.0,
                    source=NAME,
                )
            )
        return out


def _raw(bbox: Any, height: float) -> Box:
    b = bbox.to_bottom_left_origin(height)
    return (b.l, b.b, b.r, b.t)


def _head_rows(cells: list[DetectedCell]) -> int:
    """Leading rows the model marked as column headers."""
    rows: dict[int, list[DetectedCell]] = {}
    for c in cells:
        rows.setdefault(c.row, []).append(c)
    n = 0
    for r in sorted(rows):
        if r > n or not all(c.header == "column" for c in rows[r]):
            break
        n = max(n, *(c.row + c.rowspan for c in rows[r]))
    return n
