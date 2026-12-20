"""The interface every table detector implements, and what it returns."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from PIL import Image

Box = tuple[float, float, float, float]


@dataclass
class DetectedCell:
    row: int
    col: int
    rowspan: int
    colspan: int
    box: Box  # x0, top, x1, bottom in image pixels (y grows downwards)
    header: str = ""  # "column" when the model marks the cell as a column header


@dataclass
class DetectedTable:
    box: Box  # the table region in image pixels
    cells: list[DetectedCell] = field(default_factory=list)
    head_rows: int = 0  # rows the model put in a header group, if it predicts one
    score: float = 0.0  # detector confidence for the region, 0..1
    structure_score: float = 0.0  # mean confidence of the predicted grid, 0..1
    source: str = ""


class DocumentTableReader(Protocol):
    """Reads the tables of a whole file at once (Docling works this way).

    Returns tables per page index with boxes already in the layout step's PDF points
    (y up, media box lower-left at 0,0), and the pages it did not get to (time budget,
    failure), which the caller hands to a page detector instead.
    """

    name: str

    def read(
        self, path: str, pages: list[int], frames: dict[int, tuple[float, float]], budget_s: float
    ) -> tuple[dict[int, list[DetectedTable]], list[int]]: ...


class TableDetector(Protocol):
    """Finds tables in a rendered page and reads their grid.

    `image` is an RGB picture of the page; boxes are in its pixels. `regions` says where
    tables are (with a confidence), `structure` reads the grid of one region. The caller may
    adjust a region between the two (drop a caption, add a header row the region missed).
    Implementations must work on CPU and keep no state between pages except loaded models.
    """

    name: str

    def regions(self, image: Image.Image) -> list[tuple[float, Box]]: ...

    def structure(self, image: Image.Image, box: Box, score: float) -> DetectedTable: ...
