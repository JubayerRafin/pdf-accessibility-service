# 11. Tables on CPU: Docling finds and reads them, SLANet-plus checks the grid and stands in, the PDF's own text fills the cells

Date: 2026-12-20 · Status: accepted

**Context.** Until now tables were tagged as paragraphs and flagged "possible table". A screen reader then reads a
table as a run of numbers with no way to know which column or row a value belongs to. Tables come in every form:
ruled grids, tables with no lines at all (most papers and reports), merged header cells, pictures in cells, and
tables that run over pages. The engine runs on a CPU-only server (4 vCPU, 8 GB), and the license must allow
commercial use.

**Options tested** (CPU only, 4 threads, on 18 hand-checked tables: 9 from research papers in the CC0 benchmark,
9 made in LibreOffice with known structure, plus pages with no table; research notes and scripts are kept with
the project files). Each tool's own output, before any of the engine's rules:

| Tool | Found | Structure (adjacency F1) | Column headers F1 | Merged cells | False tables | s/page | Peak MB | License |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| pdfplumber (lines, then text alignment) | 12 | 0.60 | none | 0.00 | 8 / 23 | 0.12 | 84 | MIT |
| Camelot (lattice, then stream) | 11 | 0.57 | none | 0.00 | 14 / 30 | 0.27 | 241 | MIT |
| img2table (OpenCV, borderless on) | 14 | 0.67 | none | 0.25 | 6 / 26 | 0.43 | 236 | MIT |
| PP-Layout CDLA + SLANet-plus (ONNX), PDF text | 16 | 0.79 | none | 0.26 | 0 / 21 | 0.29 | 309 | Apache-2.0 |
| Table Transformer v1.1, PDF words | 16 | 0.82 | 0.77 | 0.56 | 1 / 20 | 0.46 | 1,370 | MIT |
| **Docling 2.159, TableFormer fast** | **18** | **0.97** | **0.86** | 0.24 | **0 / 21** | 1.40 | 1,949 | MIT |
| Docling, TableFormer accurate | 18 | 0.96 | 0.90 | 0.24 | 0 / 21 | 2.62 | 2,010 | MIT |

Docling found every table, including all 12 borderless ones and all 3 with pictures in cells, with no false
tables. Accurate mode was twice as slow and no better on structure. Ruled out on license: PyMuPDF (AGPL), Marker
and Surya (model weights free only under $5M revenue). MinerU is allowed but adds its own license terms and needs
far more memory. PaddleOCR's larger models (SLANeXt, PP-DocLayout) download only from Baidu or ModelScope, which
the build machine could not reach.

**Decision.**
- **Docling's fast mode reads tables by default** (`a11y_engine/tables/docling_reader.py`): its layout model
  (docling-layout-heron) finds the tables and TableFormer reads rows, columns, spans and which cells are column
  headers. Born-digital pages only, with OCR off: Docling matches its cells to the PDF's text. Pages are read in
  runs of 8 so memory stays flat on long files. Installed as `docling-slim` with only its PDF and local-model
  parts and the headless OpenCV; PyTorch and torchvision come from PyTorch's CPU-only index
  (`[tool.uv.sources]`), so no GPU or GUI library is installed.
- **Models are fetched when the image is built** (`a11y-engine fetch-table-models`, about 500 MB from Hugging
  Face) into `A11Y_TABLE_MODELS_DIR`; the worker runs with `HF_HUB_OFFLINE=1` and needs no internet access. CI
  caches the same folder and checks inside the image, offline and read-only, that Docling reads a table and that
  PyTorch is the CPU build.
- **SLANet-plus checks every grid** (`tables/combine.py`). SLANet-plus (PaddleOCR, about 7 MB of ONNX, from the
  `rapid-table` and `rapid-layout` wheels, Apache-2.0) reads the same region from the picture of the page.
  Docling builds its grid from the text it matched, so a column with no text (a column of pictures) drops out and
  shifts the header row, two rows of a long table are sometimes read as one, and it rarely marks a cell that spans
  rows. When SLANet-plus's grid fits the cells' positions better (fewer cells nearer another column's centre or
  stretching over another row or column), its grid is used inside Docling's region. When both grids have the
  same size, SLANet-plus's spans are copied onto Docling's cells where Docling has a single cell inside the span.
- **SLANet-plus stands in when Docling can't**: Docling or its models missing, less than
  `A11Y_TABLE_DOCLING_MIN_FREE_MB` (1,500) free in the container, a failed run, or pages past
  `A11Y_TABLE_DOCLING_BUDGET_S` (240 s, about 150 pages). It then finds and reads tables alone: regions checked
  against the page's text (captions dropped or cut off, side-by-side and split tables sorted out, a grouped
  header line just above added). The layout stage records which reader ran and why. `A11Y_TABLE_DETECTOR=
  slanet-plus` uses it alone.
- **Both behind small interfaces** (`DocumentTableReader.read` for whole-file readers, `TableDetector.regions`
  and `.structure` for page readers), so a model can be added or swapped without touching the rest.
- **The PDF's own text fills the grid** (`structure/tables.py`): every character goes to the cell it is drawn in,
  and every text operator to the cell that holds most of its characters. No text is read from pixels, so the tags
  point at exactly what is drawn. A grid that does not fit the text (over a quarter of the operators drawn across
  cells, fewer than 3 filled cells, under 2 rows or columns) is dropped and the text stays paragraphs. Empty rows
  and columns, a caption row at the top and note rows at the bottom are taken out. A cell stretched over several
  columns whose text is separate labels becomes one cell per column.
- **Headers by rules on the text**, strongest signal first: bold header rows over a plain body, a rule under the
  header (that is not one of the lines between every row), words over columns of numbers, then the model's header
  rows (Docling's column-header cells, or SLANet-plus's header group); a top row of grouped (spanning) headers
  brings the row under it. The first column is row headers when it is words beside numbers, or bold beside plain.
  A row with only a first cell ("Type of device:") becomes one header across the row. When the signals disagree,
  or only the model or a "first row" default decided, the table goes to the reviewer.
- **Tags**: Table > THead / TBody > TR > TH / TD, Scope on every TH (Column or Row), RowSpan and ColSpan on merged
  cells. A picture in a cell is a Figure inside its TD, with the placeholder description. A link in a cell joins
  that cell. A table that ends one page and starts the next with the same columns is one Table: its rows join the
  first page's TBody, and a header row repeated on the new page is a pagination artifact, read once.
- **Review**: uncertain headers, text drawn across cells, many empty cells, a low layout or grid confidence and
  pictures in cells are review items. The review console shows each table's size and top row, and the reviewer
  can set the number of header rows, whether the first column is headers, or read the table as one paragraph.
- **Files that already have tags** keep their tables exactly as the author made them; the repair only adds Scope
  to TH cells that have none (PDF/UA 7.5), unless the table links headers by ID.
- **Server fit (4 vCPU, 8 GB)**: one job at a time per worker, `A11Y_TABLE_THREADS` 3 (one core left for the
  rest), worker limit 4 GB and 3 CPUs in `docker-compose.yml`. Docling and SLANet-plus together peak at 2 to
  2.5 GB; veraPDF's Java heap is capped at 768 MB.
- **Not adopted: a quick pre-check to skip Docling on pages with no table.** SLANet-plus's layout model was run
  on 355 pages next to Docling: at a threshold that skips most text-only pages it missed 3 of 36 pages where
  Docling found a table, and at one that missed none it skipped only 30% of pages, saving under 0.3 s a page.

**Consequences.** Measured on the answer key with the engine's rules (`eval/results/tables.json`), Docling with
the grid check against SLANet-plus alone: found 18 against 17, structure 0.95 against 0.85, merged cells 0.88
against 0.71, column headers 0.85 against 0.85, no false tables either way. Reading tables takes about 1.9 s a
page on 3 threads instead of 0.3 s, and each job loads the models first (about 6 s), because RQ runs every job in
a fresh process. What it can't do yet: scanned pages (the engine doesn't tag scans at all yet), cells whose text is
drawn by one text operator for several cells (the grid then goes to review or is dropped), and tables in files
that already have tags but no table tags.
