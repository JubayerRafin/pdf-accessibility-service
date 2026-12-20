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


@dataclass
class DetectedTable:
    box: Box  # the table region in image pixels
    cells: list[DetectedCell] = field(default_factory=list)
    head_rows: int = 0  # rows the model put in a header group, if it predicts one
    score: float = 0.0  # detector confidence for the region, 0..1
    structure_score: float = 0.0  # mean confidence of the predicted grid, 0..1
    source: str = ""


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
