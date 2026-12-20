# 11. Tables: PaddleOCR's small models on CPU find the grid, the PDF's own text fills it

Date: 2026-12-20 · Status: accepted

**Context.** Until now tables were tagged as paragraphs and flagged "possible table". A screen reader then reads a
table as a run of numbers with no way to know which column or row a value belongs to. Tables come in every form:
ruled grids, tables with no lines at all (most papers and reports), merged header cells, pictures in cells, and
tables that run over pages. The engine runs on a CPU-only server (4 vCPU, 8 GB), and the license must allow
commercial use.

**Options tested** (CPU only, 4 threads, on 18 hand-checked tables: 9 from research papers in the CC0 benchmark,
9 made in LibreOffice with known structure, plus pages with no table; research notes and scripts are kept with
the project files):

| Tool | Found | Structure (adjacency F1) | False tables | s/page | Peak MB | License |
|---|---:|---:|---:|---:|---:|---|
| pdfplumber (lines, then text alignment) | 12 | 0.60 | 8 / 23 | 0.12 | 84 | MIT |
| Camelot (lattice, then stream) | 11 | 0.57 | 14 / 30 | 0.27 | 241 | MIT |
| img2table (OpenCV, borderless on) | 14 | 0.67 | 6 / 26 | 0.43 | 236 | MIT |
| **PP-Layout CDLA + SLANet-plus (ONNX), PDF text** | **16** | **0.79** | **0 / 21** | **0.29** | **309** | Apache-2.0 |

Not run: Docling (TableFormer) and Microsoft Table Transformer, whose models download only from Hugging Face,
and PaddleOCR's larger models (SLANeXt, PP-DocLayout), which download only from Baidu, ModelScope or Hugging
Face; the build machine could not reach those hosts. Published numbers put Docling at 1.7 s per table on 8 x86
threads and SLANeXt-wired at 0.5 s per table on CPU, against about 0.04 s for SLANet-plus. Ruled out on license:
PyMuPDF (AGPL), Marker and Surya (model weights free only under $5M revenue). MinerU is allowed but adds its own
license terms and needs far more memory.

**Decision.**
- **Detector** (`a11y_engine/tables/`): PaddleOCR's PP-Layout CDLA model finds table regions and SLANet-plus reads
  each region's grid (rows, columns, row and column spans, and a header group when it predicts one). Both are
  ONNX files of about 7 MB, Apache-2.0, shipped inside the `rapid-layout` 1.2.1 and `rapid-table` 0.3.0 wheels on
  PyPI. Only the model files are used; their pre- and post-processing is ported to numpy and Pillow (bilinear
  resizing without anti-aliasing, like OpenCV, which the models were trained with), so OpenCV is not installed
  (`[tool.uv] override-dependencies`). The table regions match the reference package's on all 21 test pages,
  and the grids on every table compared.
- **Behind one interface** (`TableDetector`: `regions(image)`, `structure(image, box, score)`), so a second model
  (Docling for headers, a scan model) can be added or swapped without touching the rest.
- **Regions are checked against the page's text** before the grid is read: a region that is only a caption is
  dropped, a caption the region took in is cut off its top, a region wrapped around two side-by-side tables gives
  way to the two, a table found as two stacked pieces is joined, and a header line just above the region (grouped
  column headers are often left out) is added.
- **The PDF's own text fills the grid** (`structure/tables.py`): every character goes to the cell it is drawn in,
  and every text operator to the cell that holds most of its characters. No text is read from pixels for
  born-digital pages, so the tags point at exactly what is drawn. A grid that does not fit the text (over a
  quarter of the operators drawn across cells, fewer than 3 filled cells, under 2 rows or columns) is dropped
  and the text stays paragraphs, as before. Empty rows and columns, a caption row at the top and note rows at the
  bottom are taken out. A cell the model stretched over several columns whose text is separate labels becomes one
  cell per column.
- **Headers by rules on the text**, strongest signal first: bold header rows over a plain body, a rule under the
  header (that is not one of the lines between every row), words over columns of numbers, then the model's header
  group; a top row of grouped (spanning) headers brings the row under it. The first column is row headers when it
  is words beside numbers, or bold beside plain. A row with only a first cell ("Type of device:") becomes one
  header across the row. When the signals disagree, or only the model or a "first row" default decided, the table
  goes to the reviewer.
- **Tags**: Table > THead / TBody > TR > TH / TD, Scope on every TH (Column or Row), RowSpan and ColSpan on merged
  cells. A picture in a cell is a Figure inside its TD, with the placeholder description. A link in a cell joins
  that cell. A table that ends one page and starts the next with the same columns is one Table: its rows join the
  first page's TBody, and a header row repeated on the new page is a pagination artifact, read once.
- **Review**: uncertain headers, text drawn across cells, many empty cells, a low grid confidence and pictures in
  cells are review items. The review console shows each table's size and top row, and the reviewer can set the
  number of header rows, whether the first column is headers, or read the table as one paragraph instead.
- **Files that already have tags** keep their tables exactly as the author made them; the repair only adds Scope
  to TH cells that have none (PDF/UA 7.5), unless the table links headers by ID.
- **Settings**: `A11Y_TABLES_ENABLED` (default on), `A11Y_TABLE_DETECTOR`, `A11Y_TABLE_THREADS` (default 4). When
  the models or ONNX Runtime are missing (or on Python 3.15, which ONNX Runtime has no wheels for yet), tagging
  goes on without tables and the layout stage says why.

**Consequences.** Tables on born-digital pages are tagged with headers a screen reader can announce, at about
0.1 s per page to find tables and 0.1 to 0.5 s per table to read the grid, within the 8 GB server (about 400 MB
for the whole process). What it can't do yet: scanned pages (the engine doesn't tag scans at all yet), a
borderless table of pictures that the layout model doesn't see as a table, cells whose text is drawn by one text
operator for several cells (the grid then goes to review or is dropped), and tables in files that already have
tags but no table tags. Header rules reach about 0.85 F1 for column headers on the answer key; a header model
(Docling) is the next step if that is not enough.
