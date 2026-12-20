# 16. Scanned pages: Tesseract reads first, PaddleOCR where Tesseract is unsure, as an invisible text layer

Date: 2026-12-20 · Status: accepted

**Context.** Towns keep many scanned PDFs: old minutes, signed letters, forms filled in by hand and faxed. A
scanned page is a picture of text. It has no text a screen reader can read, so until now the engine gave such
files only the settings fixes and said "scan" in the review. The engine runs on a CPU-only server (4 vCPU,
8 GB, one job at a time with 3 cores and 4 GB), the license must allow commercial use, and the page must look
exactly as before.

**Options tested** (CPU only, 3 threads, each page rendered by PDFium at 300 dpi as the engine does). 149 pages
with an answer key: 100 real scans whose words were typed by people (FUNSD test: 50 English faxes and forms;
XFUND es validation: 50 Spanish forms) and 49 simulated scans of typed documents (19 of our Word-style documents
and the 4 public US government PDFs of the showcase in English, 8 Spanish documents of our own) in three
profiles: a 300 dpi grey office scan with a slight tilt, a 200 dpi black-and-white fax, a 150 dpi blurred
phone-quality scan. Characters are scored by position: each character read goes to the true word under it, so
a word read in the wrong place counts as wrong. CER = characters wrong, missing or read where no word is,
divided by the characters of the answer key. Research scripts and full results are kept with the project files
(`pdf-accessibility-service-research/ocr/`).

| Engine | Typed docs, English CER | Typed docs, Spanish CER | Spanish accents right | Real forms, English (FUNSD) | Real forms, Spanish (XFUND) | s/page | Peak MB | License |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| **Tesseract 5.5, tessdata_fast** | **1.7%** | **1.2%** | **98.4%** | 26.4% | 7.5% | **1.5** | 465 | Apache-2.0 |
| Tesseract 5.5, tessdata_best | 1.6% | 1.1% | 97.4% | 26.6% | 7.5% | 3.0 | 481 | Apache-2.0 |
| Tesseract, English and Spanish models together | 1.6% | 1.2% | 94.6% | 26.8% | 7.5% | 4.4 | 443 | Apache-2.0 |
| **PaddleOCR PP-OCRv5 Latin, PP-OCRv3 detection (ONNX)** | 4.0% | 4.7% | 96.0% | **12.3%** | **6.0%** | 2.7 | 774 | Apache-2.0 |
| RapidOCR default, PP-OCRv4 Chinese models (Docling's default OCR) | 6.9% | 12.9% | 0.2% | 18.5% | 18.1% | 3.1 | 828 | Apache-2.0 |
| OnnxTR (docTR) DB MobileNet + PARSeq multilingual | 2.0% | 0.5% | 99.2% | 22.8% | 8.3% | 8.1 | 3,165 | Apache-2.0 |

- Tesseract is the best and lightest on typed and printed pages, and its fast models are as accurate as the
  best ones at half the time. On noisy faxes and forms it falls apart (it misses 11% of FUNSD's words).
- PaddleOCR v5 is twice as good on those faxes and forms, but on clean typed pages it now and then misses a
  whole line (3 to 4% of words), so it is not the first choice there. Its larger detection model (PP-OCRv5
  server) took 15 s a page.
- Docling's default OCR (RapidOCR with the Chinese PP-OCRv4 models) drops Spanish accents (0.2% right) and is
  weaker everywhere. Docling can also run Tesseract or OnnxTR, tested here directly; EasyOCR was not tested.
- OnnxTR is good on clean Spanish pages but slow and the heaviest in memory.
- Reading a page with English and Spanish models together costs accents (94.6% against 98.4%), so the file's
  language is picked once.

**Decision.**
- **Only pages that are pictures of text are read** (`ocr/detect.py`): fewer than 20 visible letters or
  digits, and pictures covering at least half of the page. A scan that already has an invisible text layer (the
  scanner's own OCR) keeps it and is tagged with a note for the reviewer. A page with a big picture and some real
  text (a stamped page number, a poster) is not read, so nothing is read twice; it is counted in the report. All
  other pages, and so all born-digital files, are untouched by this stage and cost nothing.
- **Hybrid reading** (`ocr/read.py`, `ocr/engines.py`): Tesseract (fast models) reads each page; when its
  confidence is under 0.92 (chosen on the dev half of the test pages), PaddleOCR reads the page again and its
  reading is kept. On the test pages this gives 1.6% CER on English typed documents, 1.2% on Spanish, 12.3% on
  FUNSD and 5.1% on XFUND, at about 3 s a page on average: typed pages pay for Tesseract only. The first page
  with enough text is read with every configured language (`A11Y_OCR_LANGUAGES`, English and Spanish by
  default), its language is guessed, and that language's model reads the file. Sideways and upside-down pages
  are found with Tesseract's orientation check (when the first reading is poor or its words stand upright) and
  read turned. Table rules that OCR reads as "|" are cut off, and words that lie on real text the page already
  has are dropped.
- **An invisible text layer, proven to change nothing** (`ocr/layer.py`): each word is drawn after the page's
  own content, in text render mode 3 (neither filled nor stroked), with an embedded one-glyph font whose glyph
  is a line from corner to corner closed on itself, so it encloses no area: even a viewer that ignored render
  mode 3 would paint nothing, and PDF viewers still get a full-height box to select and find the word. The page's
  own content is wrapped in q/Q so its graphics state can't leak into the layer. The font is a Type 0 font with
  Identity-H, widths and a ToUnicode map, as PDF/UA 7.21 asks. The integrity check takes exactly the layer's
  operators back out and requires the rest to be the original operators, byte for byte and in order; pixels must
  be identical, and no page may lose text.
- **Then layer pages are tagged like any other page.** The structure step reads the layer's text (one size per
  line, from Tesseract's row height), the scanned picture behind it becomes a background artifact, and tables on
  scans are read by Docling from the layer's text, as on born-digital pages. A picture counted as being inside
  a table cell must now lie within the table, so a scanned page behind a table is not taken for a cell's picture.
- **Uncertain text goes to the reviewer.** A page whose mean word confidence is under 0.80, or with over 25%
  of words under 0.60, is marked uncertain; a block whose words average under 0.75, or with over 30% of words
  under 0.60, gets "read from the scan with low confidence; check its text". A scan that seems to hold a picture
  or chart (inked areas no word covers) gets a note: the picture is part of the scanned image and can't get its
  own description, so the reviewer says what it shows in the text around it. Pages not read (no OCR models, the
  time budget used up) make the file untagged, with the reason, rather than tagged with pages that say nothing.
- **A reviewed plan is written again without reading again.** The words the OCR put on each page are stored
  with the job (`plans/<job>-ocr.json`, same deletion rules as the plan) and put back as they were, so the plan's
  operator numbers still fit and nothing changes between review rounds.
- **Models are fetched when the image is built** (`a11y-engine fetch-ocr-models`, about 50 MB: Tesseract's
  English, Spanish and orientation files from the tessdata_fast 4.1.0 release, and PaddleOCR's detection and
  Latin recognition models as ONNX from Hugging Face at a pinned revision), each checked against its SHA-256, into
  `A11Y_OCR_MODELS_DIR`. Tesseract runs through `tesserocr`, whose wheels carry the library, so the image needs no
  system packages; PaddleOCR's models run on ONNX Runtime, which the engine already had, through RapidOCR's
  runner.
- **Limits**: `A11Y_OCR_BUDGET_S` (420 s) for one file's reading; the remaining scanned pages are listed as
  not read. `A11Y_OCR_ENABLED=false` turns the stage off.

- **The language of a scanned form** comes from its OCR text. Forms have too few common words for the usual
  guess (27 of the 100 real forms got none, and veraPDF failed them on 7.2-34), so when the text came from OCR
  the language is chosen between the OCR languages by common form words and Spanish letters, needing a 1.5:1
  lead, and marked for the reviewer. On the true text of the 100 forms it never picks the wrong one.
- **Heading sizes on a scan** come from OCR line heights, which vary by a few percent within one style; sizes
  within 12% count as one heading style on scanned pages (born-digital pages keep exact sizes). Heading levels
  on the typed document scans: 47% right before, 72% after.
- **Memory**: the OCR models are freed once a file is read, before the table models load (about 0.2 GB less
  at the peak).

- **Scans that already have a hidden text layer** (a scanner's, OCRmyPDF's or a records system's) keep it: no
  second layer is added, and the pages are tagged from that text with a note that it was not checked.

**Measured** (`eval/scripts/ocr_eval.py` in CI, 148 files, one file per process as the job queue runs it; full
table in the README): all 148 are tagged and clean in veraPDF, with 0 pages changed. Typed documents scanned in
English and Spanish: 1.4% and 1.1% wrong characters; 6 of 6 turned pages; 6 of 6 scans with another tool's
layer; real English forms (FUNSD) 11.8% and Spanish forms (XFUND) 5.1% wrong characters. Reading takes 2.5 to
3.7 s a page on typed scans and about 7 s on forms (PaddleOCR reads most of them); one job's engine process
peaks at 2.2 to 2.7 GB with the table models.

**Consequences.** Scanned PDFs are now tagged, with their text readable, searchable and selectable, and the
reviewer sees where the reading is uncertain. Born-digital files are not affected (no page is rendered or read).
A typed scan costs about 2 s a page for reading; a noisy one about 5.5 s. Memory: Tesseract and PaddleOCR
together add up to about 0.7 GB while a file is read, and are freed before the tables are read. What this can't fix yet: handwriting (not measured on its own;
neither engine is made for it), and pictures inside a scan, which have no description of their own. Both readers are behind one small interface
(`OcrEngine.read`), so a better model can replace either without touching the layer or the tagging.
