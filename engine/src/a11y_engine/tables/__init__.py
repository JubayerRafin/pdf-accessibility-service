"""Find tables on born-digital pages and read their grid (rows, columns, merged cells).

A detector only looks at a picture of the page and says where tables are and how their
cells are laid out. It never reads or changes text: the structure step fills each cell
with the PDF's own characters, so the tags point at exactly what is drawn.

Detectors sit behind one small interface (`TableDetector`) so a second model can be added
or swapped without touching the rest of the engine. See docs/decisions/0011.
"""

from a11y_engine.tables.base import DetectedCell, DetectedTable, TableDetector
from a11y_engine.tables.find import find_tables, get_detector

__all__ = ["DetectedCell", "DetectedTable", "TableDetector", "find_tables", "get_detector"]
