# PDF accessibility service

A free PDF accessibility checker that runs in the browser, and a fix engine that tags PDFs for screen readers,
and checks and fixes Word files, with a person reviewing every fixed file.

- **Checker:** 25 automated checks, each explained in plain words with how to fix it. The file is read on the
  visitor's device and never uploaded; the page's security policy blocks sending it anywhere.
- **Engine:** FastAPI service with a fixed ten-stage pipeline. It tags untagged born-digital PDFs (headings,
  paragraphs, lists, figures, links, tables with header cells and merged cells, bookmarks, headers and footers
  as decoration), reads scanned pages with OCR on CPU and gives them an invisible text layer, repairs files that
  already have tags while keeping (and completing) the author's tables, lists and descriptions (and turns the lines
  an author left as plain text that are headings on the page into headings), fixes document settings and font text
  maps, embeds free fonts with the same letter widths for fonts a file doesn't carry, proves that no page looks
  different, and validates every output with veraPDF. A review console walks a person through each file before it
  goes back, with the reason for every rule that still fails.
- **Word files:** a .docx is checked with the rules of Word's Accessibility Checker, fixed where that is safe
  without changing the look (typed headings, skipped heading levels, table header rows, title, language, picture
  descriptions), and turned into a tagged PDF with LibreOffice on the CPU; the client gets both files
  ([ADR 22](docs/decisions/0022-word-files.md)).
- **Online flow for pilots:** a client opens an access link, sends PDFs, Word files or a ZIP of them, follows each file
  through the queue and the review, and downloads the fixed files with a plain-language report. Files are
  deleted by date (7 days by default). The whole service runs on one CPU server with Docker Compose.
- **Safe with clients' files:** every file runs in a child process with a time and a memory limit, intake
  refuses files built to inflate to gigabytes before any heavy reader opens them, and a file whose worker died
  goes back in line by itself ([security](docs/security.md), [ADR 17](docs/decisions/0017-limits-and-isolation.md)).
- **Measured:** **148 of 148** scanned test files (typed documents, real forms, turned pages) are read, tagged
  and pass every machine-checkable veraPDF rule; **82 of 96 (85.4%)** simple born-digital files pass every machine-checkable veraPDF PDF/UA-1
  rule after the engine, and **347 of 370 (93.8%)** already-tagged files (none did before; 294 before the engine
  fixed the causes of the failures that were left, ADR 18), with **0 pages** that look or draw differently; the checker agrees with veraPDF on **97.3%** of 3,929 file-rule pairs from 352 public PDFs, and
  reads the structure of every one of 1,518 files in a wider test set that a PDF reader can open, or gives a
  clear message (password, too large, damaged).

> Automated checks find common problems. They can't tell whether a file is accessible to every reader:
> reading order, the quality of picture descriptions, colour contrast and meaning still need a person to check.

**To launch:** the steps that need the owner's accounts, money or decisions (domain, server, keys, mail service,
privacy and terms, payments, first clients) are in [docs/launch-checklist.md](docs/launch-checklist.md).

## Demo

**Live site:** [readablepdfs.com](https://readablepdfs.com). The checker is free and needs no sign-up; there are two
sample files to try.

![Walk through Readable PDFs: the start page, a sample file being checked, its score of 30 out of 100, one problem opened with why it matters and how to fix it, then the prices](docs/media/demo.gif)

| Desktop report | Phone-width report | Pricing |
|---|---|---|
| ![Report for the untagged sample on desktop: score 30 out of 100, 9 problems, and the missing tags problem opened to show why it matters and how to fix it](docs/media/desktop-report.png) | ![The same report on a narrow screen: the score, counts of problems and passed checks, and the list of problems in one column](docs/media/phone-report.png) | ![Pricing page: 2.50 dollars a page for the first 500 pages, 1.75 dollars after that, and the first file free up to 10 pages](docs/media/desktop-pricing.png) |

Captured from the live site on 2026-12-25.

The home page with reduced motion on. With the system setting or the "Reduce motion" switch in the footer,
there is no smooth scrolling and results appear at once
([design decision](docs/decisions/0024-yellow-checker-first-design.md)).

![The home page: a yellow heading, "Can everyone read your PDF? Find out now.", above a box to drop a PDF](docs/media/home.png)

## Real public PDFs, before and after

The `/see-it-work` page plays what a screen reader gets from three of these files, before and after the fix
([how it was made](docs/see-it-work.md)). Until a person has read each fixed file from start to end, the page says so.

Four public-domain documents from the U.S. Congress, run through the engine with no Claude API key, before the
review by a person that every file gets. Every page looks exactly the same after the fix (0 pixels changed).

| Document | Checker score | veraPDF rules failing | What a person still checks |
|---|---:|---:|---|
| Meeting agenda, March 2024, untagged | 41 → 97 | 6 → 0 | make the title and "Agenda" headings, nest the sub-items |
| Meeting agenda, December 2026, untagged | 43 → 100 | 9 → 2 | words with a broken "ti" ("Legisla ve"), two section headings, the title |
| Clerk of the House report, already tagged | 66 → 87 | 11 → 2 | a picture description, the title, 4 fonts not embedded (embedded since; see below) |
| Data governance excerpt, already tagged | 86 → 100 | 9 → 0 | the two heading levels the engine changed |

The two tagged files kept the author's tags; the engine repaired them (link descriptions, footnote IDs, heading
levels, a placeholder for the picture with no description). No file here got a picture description from the
engine: without a Claude API key a tagged picture gets the placeholder
"Description needed", which a person must replace before approval. The files, the full list of what a person
still has to check, and how to run it again are in [docs/showcase](docs/showcase/). Since then the engine also
embeds the Clerk report's four missing fonts (Times New Roman and Arial) with same-width free fonts, and the
engine test that runs veraPDF on it finds no failing rule; the table shows the run before that change.

## Results

Measured 2026-12-20 on the CC0 [PDF-Accessibility-Benchmark](https://github.com/Anukriti12/PDF-Accessibility-Benchmark)
(Kumar, Padath and Wang, ASSETS 2025) at commit 9f176e08, plus the six prototype samples: 353 unique files, 352
that veraPDF could open. veraPDF 1.30.4, PDF/UA-1 profile. One in five files (by SHA-256) is a frozen test split
that was never used to tune the checker.

### Checker vs veraPDF (target 90%)

Overall **97.3%** agreement on 3,929 file-rule pairs; **97.3%** on the 657 pairs of the frozen test split.

| Check | veraPDF rules | Files | Agreement | Only checker flags | Only veraPDF flags |
|---|---|---:|---:|---:|---:|
| tagged | 6.2-1, 7.1-11 | 352 | 100.0% | 0 | 0 |
| displayTitle | 7.1-10 | 352 | 100.0% | 0 | 0 |
| metadata | 7.1-8, 7.1-9 | 352 | 100.0% | 0 | 0 |
| lang | 7.2-34 | 352 | 99.7% | 1 | 0 |
| contentTagged | 7.1-3 | 352 | 97.2% | 10 | 0 |
| roles (tagged files) | 7.1-5 | 244 | 100.0% | 0 | 0 |
| alt (tagged files) | 7.3-1 | 150 | 79.3% | 31 | 0 |
| headingOrder (tagged files) | 7.4.2-1 | 51 | 100.0% | 0 | 0 |
| lists (tagged files) | 7.2-20 | 53 | 100.0% | 0 | 0 |
| tableScope (tagged files) | 7.5-1 | 14 | 92.9% | 1 | 0 |
| tabOrder | 7.18.3-1 | 202 | 100.0% | 0 | 0 |
| formFields | 7.18.1-3 | 1 | 100.0% | 0 | 0 |
| linkTags | 7.18.5-1 | 200 | 98.0% | 4 | 0 |
| linkText | 7.18.5-2 | 200 | 100.0% | 0 | 0 |
| fonts | 7.21.4.1-1 | 351 | 100.0% | 0 | 0 |
| unicode | 7.21.7-1 | 351 | 82.9% | 0 | 60 |
| permissions | 7.16-1 | 352 | 100.0% | 0 | 0 |

Where they differ, and why: the **alt** check also warns when a tagged file draws pictures but tags none of them
as figures, which veraPDF doesn't test. The **unicode** check counts characters that come out as nonsense, while
veraPDF rule 7.21.7-1 asks for a ToUnicode map on every font, so it flags fonts that still extract fine.
Seven checks (title, text layer, headings, tables, table structure, suspects, bookmarks) have no single matching
veraPDF rule and are not in this table.

### Every file read, and an honest score (1,518-file wide test set)

The wide test set ([docs/corpus.md](docs/corpus.md)) adds public files from veraPDF, qpdf, the US Government
Publishing Office, pypdf and the PDF Association, Korean and English seed files, and encrypted, compressed,
damaged and very large variants. When pdf-lib can't open a file, the structure is now read with pdf.js, which
the checker loads anyway, so the backup adds no download. A check that couldn't run counts as not passed, and
with too much unchecked there is no score ([decision 8](docs/decisions/0008-backup-reader-and-honest-score.md)).

| | Before | After |
|---|---:|---:|
| Every check ran | 1,384 | 1,427 |
| Structure unread, yet a score shown | 55 (16 of them 90 or more) | **0** |
| Only tab order unchecked (score is a floor) | 0 | 12 |
| Clear message instead of a score | 79 | 79 |
| Crash or wrong result | 0 | 0 |

- On the files that needed the backup, veraPDF agreement is 98.0% on 734 pairs (was 97.6% on 413).
- The benchmark above is unchanged at 97.3%; reading all 352 files with the backup alone gives 96.2%.
- Not checked by the backup: tab order (pdf.js doesn't expose it) and tags with no content on any page.

### Engine tagging (phase 2 gate: 80% clean, zero visual change)

![What the engine found on a Word-style report and a two-column paper: roles as coloured boxes, reading order as numbers](docs/media/structure-demo.png)

Measured 2026-12-20 with `make eval` (`eval/scripts/structure_eval.py`), veraPDF 1.30.4 PDF/UA-1, no Claude
(every figure gets the placeholder "Description needed", which the review console requires a person to replace
before approval). Of the 352 benchmark files, 252 already have tags; they are measured in the next section. "Simple born-digital" means untagged, no form fields, text on every page and every
font embedded in the original (so the gate stays comparable with earlier runs; the engine now embeds missing
standard fonts, see [Fonts that are not embedded](#fonts-that-are-not-embedded)).

| Set | Untagged files | Tagged by the engine | Clean in veraPDF | Gate set clean | Pages that changed |
|---|---:|---:|---:|---:|---:|
| Synthetic Word-style documents (agendas, minutes, policies, reports, notices, newsletters) | 24 | 24 | 24 | 24 / 24 | 0 |
| Benchmark: papers with links | 66 | 66 | 60 | 45 / 51 | 0 |
| Benchmark: papers with tables | 27 | 27 | 19 | 9 / 17 | 0 |
| Prototype samples (one scanned, read with OCR) | 4 | 3 | 3 | 1 / 1 | 0 |
| Benchmark: semantic tagging | 4 | 4 | 4 | 3 / 3 | 0 |
| **All of the above** | 125 | 124 | 110 | **82 / 96 (85.4%)** | **0** |

- **Zero visual change, proven per page:** drawing operators with the added tags taken out are byte-identical
  to the original, and PDFium renders are pixel-identical, on every page of every tagged file. Text is identical,
  or better where the engine added font text maps.
- **Median failing veraPDF rules per file: 12 before, 0 after.** Of the 124 untagged files the engine tags, 110
  pass every machine-checkable rule (107 before ADR 18; the last font that wasn't embedded, a Helvetica-Oblique,
  now gets URW's Nimbus Sans Italic, and the font of an empty form field's appearance is embedded too). What still fails, each with its reason in the review console: math fonts
  whose glyph names have no standard Unicode meaning on 13 files, and the language of one file with no readable
  text; the PDF/UA identifier waits on those 14. No table rule fails on any file the engine tagged.
- **Frozen test split** (never used for tuning): 12 of 15 gate files clean (80%). The number is small, and the
  misses are the same font problems.
- **Structure on the synthetic set**, whose source is known: heading detection F1 1.0, heading levels 100%
  right, reading order Kendall tau 1.0 (targets 0.85 and 0.90). These are simple one-column documents; the
  benchmark has no labels for headings or order, so those numbers are not measured on papers yet.
- **Sidebar pages, 2026-12-26** (a narrow column beside a wide one, such as a CV): read column by column now, not
  across both. Checked for side effects by comparing the old and new order on 261 pages of the benchmark at commit
  `9f176e0` (its untagged files of up to 25 pages) and 73 pages of our own test files. One page changed, a journal's
  first page, and it is better: its margin notes no longer interrupt the abstract.
- **Wrapped list items, 2026-12-26:** an item whose second line starts right under its bullet stays one item. Old and
  new compared on 126 pages (54 files of up to 12 pages, from the same benchmark commit and our own samples): 17 pages
  changed, some of them copies of one paper. We read each change: items and references that were cut off now keep the
  rest of their sentence.
- **Not tagged here and said so:** 1 password-protected. Files with form fields are now tagged, and the scanned
  sample is read with OCR and tagged ([Scanned pages](#scanned-pages-ocr)); it stays out of the gate, which
  counts files with text on every page. Two files with tag marks
  but no tree and an empty form dictionary (no fields) are now rebuilt and clean; an empty form dictionary no
  longer counts as form fields.
- **Tables** ([ADR 11](docs/decisions/0011-tables-on-cpu.md)) are found and read on CPU by Docling's fast mode,
  each grid checked against SLANet-plus's reading of the same region, and every cell filled with the PDF's own
  text, so nothing on the page changes. Header rows and row headers come from rules on the text (bold, rules,
  words over numbers, Docling's header cells); every header cell gets a Scope, merged cells get RowSpan and
  ColSpan, pictures in cells become figures inside the cell, and a table over several pages is one table.
  Uncertain headers, text drawn across cells and pictures in cells go to the reviewer, who can change the header
  rows or read the table as text. Measured on 18 hand-checked tables (`eval/scripts/table_eval.py`, 9 from the
  benchmark's papers, 9 made with known structure, plus pages with no table):

  | Reader | Tables found | Structure (adjacency F1) | Exact rows and columns | Column headers F1 | Row headers F1 | Merged cells right | False tables |
  |---|---:|---:|---:|---:|---:|---:|---:|
  | **Docling fast, grid checked by SLANet-plus (default)** | **18 / 18** | **0.95** | **16** | 0.85 | 0.80 | **0.88** | **0** |
  | SLANet-plus alone (fallback) | 17 / 18 | 0.85 | 12 | 0.85 | 0.76 | 0.71 | 0 |

  9 of the 18 tables go to the reviewer (an unsure header or text across cells). On 300 random files from the
  wide test set (`eval/scripts/table_wide.py`, first 3 pages of each), the table code never failed: 30 tables
  on the 188 pages with text, 4 of them for review, at most 2.5 GB. Reading tables takes about
  2 s per page on 3 cores and 1.9 GB at its peak; SLANet-plus alone takes 0.6 s and 0.4 GB, and stands in when
  Docling is missing, short of memory, failing, or past its time budget on a long file. Charts drawn with lines
  become one figure with their axis labels inside; shaded rows and boxes behind text stay background, and
  sentences over a chart stay text. Any figure that covers over 40% of a page or holds more than 40 letters is
  flagged for a person to check.
- **Speed:** the engine's own work (layout and tables, tags, fonts, settings) takes a median of 2.1 s per page
  on the Word-style set and 3.5 to 3.7 s on papers, on one CPU core per file with four files at a time; reading
  tables is most of it (0.09 and 0.56 s per page without tables). With three veraPDF runs per file (before,
  after, and the identifier check), a file takes 8 to 15 s per page here; veraPDF's Java start-up is a large part
  of that.
- **140 figures** across the tagged files are waiting for alt text from a person, or from Claude when a key is
  set. Alt text quality is not measured yet: it needs a person to rate the drafts.

### Picture descriptions with Claude (cost, measured without a key)

With `ANTHROPIC_API_KEY` set, Claude drafts a description for each picture, in untagged and already-tagged files
alike, following W3C alt text practice: decorative pictures become artifacts, charts, diagrams and maps get a
long description, pictures of text get their words. Every draft is marked in the review console and must be
checked by a person before a file can be approved. Each call is priced before it is sent against a per-file cap
($1) and a per-day cap for the server ($20); when a cap is reached, the rest of the pictures wait for the
reviewer ([ADR 14](docs/decisions/0014-alt-text-drafts.md)).

Measured 2026-12-20 with `eval/scripts/alt_text_eval.py` in dry mode (the real code path with a stand-in for the
API) on 137 local files: 105 pictures in 60 files would be sent, 46 of them in tagged files that got no draft
before. With `claude-opus-5-5`, a picture costs about $0.02 to $0.07 depending on answer length (median input
1,173 tokens), a file with pictures a median of $0.04, the dearest $0.41 to $0.77, and no file reached the $1
cap. Draft quality needs a person to grade a live run (`--live --max-usd 2`).

Run it on one file: `make verapdf`, then `make fix PDF=path/to/file.pdf`.

### Same picture, same description

A picture that appears again, in the same file or in the client's other files under review, is described once:
the console shows every copy with its own picture, the reviewer unticks any that differs, and the description is
used for the rest. Copies are found by how the picture looks (shape, light and dark pattern, colours), so a logo
encoded again or placed at another size still matches; nothing is copied without the reviewer, and other
clients' files are never compared ([ADR 18](docs/decisions/0018-same-picture.md)).

On 159 government PDFs (2,378 pictures, 37 s on one core), about 96% of suggested copies were the same picture
by a person's check of a random sample; the rest looked alike from afar (two letterheads naming other people).

### Read it as a screen reader will

The review console's last step lists the fixed file's tags in the order a screen reader reads them: headings with
their levels, paragraphs, list items by nesting, table rows (header rows marked), and each picture's description.
It counts what a screen reader user would trip over: no headings, pictures without a description, empty items,
and characters a reader can't say as letters, such as Word's Calibri "ti" ligature mapped to "Ɵ". It reads the
fixed file itself, so it shows what the client gets whether the tags came from the engine, the author or OCR.

### Scanned pages (OCR)

A page with almost no real text and a picture over half of it is a scan. The engine reads it on CPU with
Tesseract, and again with PaddleOCR when Tesseract is unsure (noisy faxes, forms), and adds the words as an
invisible text layer over the picture; then the page is tagged like any other. Only scanned pages are read, so
born-digital files cost nothing extra ([ADR 16](docs/decisions/0016-ocr-on-cpu.md)).

Measured 2026-12-20 with `eval/scripts/ocr_eval.py` in CI (veraPDF 1.30.4 PDF/UA-1, no Claude, one file at a
time in its own process as the job queue runs it, 3 cores) on 148 files with an answer key: our 24 Word-style
documents and the 4 public showcase PDFs printed and scanned in three qualities (a 300 dpi office scan, a 200 dpi
fax, a 150 dpi blurred phone scan), 8 Spanish documents of our own, 6 pages turned sideways or upside down, 6
scans that came with a hidden text layer from another tool (Tesseract's PDF output, as OCRmyPDF and many
scanners and records systems write), and 100 real scanned forms whose words were typed by people (FUNSD: 50 English faxes; XFUND: 50 Spanish forms).
"Wrong characters" counts each character against the true word at that place on the page.

| Set | Files | Tagged and clean in veraPDF | Pages that changed | Wrong characters | Words exactly right | Reading time per page | Whole job per page |
|---|---:|---:|---:|---:|---:|---:|---:|
| Typed documents, scanned (English) | 28 | 28 | 0 | 1.4% | 97.6% | 2.5 s | 10.4 s |
| Typed documents, scanned (Spanish) | 8 | 8 | 0 | 1.1% | 98.5% (accents 97.8%) | 3.7 s | 14.8 s |
| Pages turned 90, 180, 270 degrees | 6 | 6 | 0 | (98.9% of words found) | | 6.7 s | 19.1 s |
| Scans with another tool's hidden text layer (kept, not read again) | 6 | 6 | 0 | 0.2% | 99.1% | none | 7.2 s |
| Real English forms and faxes (FUNSD) | 50 | 50 | 0 | 11.8% | 79.9% | 6.4 s | 19.5 s |
| Real Spanish forms (XFUND) | 50 | 50 | 0 | 5.1% | 89.7% (accents 90.1%) | 6.9 s | 21.8 s |
| **All** | **148** | **148** | **0** | | | | |

- **The page looks exactly as before:** on every page of every file, the drawing operators with the text layer
  taken out are byte-identical to the original, and PDFium renders are pixel-identical.
- **By scan quality** (typed documents): 0.3% wrong characters on the office scan, 1.4% on the phone scan,
  2.9% on the fax.
- **Structure on the typed documents, whose source is known:** headings found F1 0.98, heading levels 72%
  right (a scan has no bold, and sizes come from line heights), reading order Kendall tau 1.0.
- **Uncertain reading goes to the reviewer:** a block read with low confidence is flagged "check its text", and
  a page read with low confidence is marked; a scan that holds a picture or chart gets a note, since the
  picture can't get its own description. On forms, where few common words show the language, the language is
  chosen between the OCR languages (English and Spanish by default) and marked for the reviewer.
- **A scan that already has a hidden text layer** from another tool keeps it (no second layer) and is tagged
  from it, with a note that its text was not checked.
- **Memory:** one job's engine process peaks at 2.2 GB on typed scans and 2.7 GB on the real forms (tables
  included; the OCR models are freed before the tables are read). veraPDF's Java runs on its own and peaked at
  1.4 to 1.9 GB on the typed scans.
- **Time:** the whole job includes three veraPDF runs and loading the models for each file, so one-page files
  pay most for those; reading itself is 2.5 to 3.7 s a page on typed scans and about 7 s on forms, where
  PaddleOCR reads most pages. CI runners vary: an earlier run of the same set read typed scans at 1.9 s a page.
- Not covered yet: handwriting, and descriptions for pictures inside a scan.

### Engine repair of files that already have tags (370 files)

Measured 2026-12-20 with `make eval` (`eval/scripts/retag_eval.py`), veraPDF 1.30.4 PDF/UA-1, no Claude, on every
already-tagged file of up to 60 pages: 257 from the benchmark and the prototype samples, and 113 public US
government documents from the wide test set (Word and InDesign exports, 4 longer ones left out for time). Most
exported tags hold 99% of a document's text and are wrong at the edges, so the engine **keeps the author's tree
and repairs it**, and rebuilds only when the tree holds under half of the text and has no tables or notes
([ADR 10](docs/decisions/0010-repair-existing-tags.md)). "Before" is the file as it came in; with settings fixes
only, as the engine did until now, 1 of the 370 files was clean.

| Set | Files | Clean before | Clean after | Fonts embedded: clean after | Median failing rules | Pages changed | Author structure lost |
|---|---:|---:|---:|---:|---:|---:|---:|
| Benchmark (papers, mostly InDesign and Word) | 255 | 0 | 242 | 111 / 111 | 9 → 0 | 0 | 0 |
| Public government documents (wide test set) | 113 | 0 | 103 | 44 / 44 | 5 → 0 | 0 | 0 |
| Prototype samples | 2 | 1 | 2 | 2 / 2 | 0.5 → 0 | 0 | 0 |
| **All** | **370** | **1** | **347 (93.8%)** | **157 / 157 (100%)** | | **0** | **0** |

"Fonts embedded" means the original carried all its fonts; the other 213 files now get same-width free fonts
where that is safe (next section), and 190 of them are clean. Before ADR 18 the engine made 294 of the 370 clean.

- **Nothing of the author's lost:** tables (73 files), headings, lists, figures, notes and links are all still
  there after the repair, and all 248 picture descriptions the authors wrote are kept. 362 files were repaired
  and 8 rebuilt.
- **Zero visual change, proven per page**, now including the form XObjects a page draws: drawing operators with
  the added marks taken out are byte-identical, PDFium renders are pixel-identical, and text is identical or
  better. If a repair ever made a veraPDF rule fail, the file would go out with settings fixes only; it didn't
  happen on these files.
- **Rules fixed** (files failing before → after): fonts not embedded 213 → 12, content outside the tree 227 → 0, link and annotation
  descriptions 181 → 0, links outside the tree or in a paragraph 72 → 0, embedded fonts missing a letter the page
  draws 19 → 0, table rows that don't line up 18 → 1, cells and list items with other children 7 → 0, decoration
  tagged twice 2 → 0, layer configurations without a name 30 → 0, figures without a description 164 → 0 (placeholder, which
  blocks approval until a person writes one), custom tags with no standard meaning 89 → 0, skipped heading levels
  55 → 0, notes without an ID 30 → 0, table header cells without a Scope 25 → 0 (only the attribute is added;
  the author's rows and cells stay as they are), plus the settings rules (title, language, display title, tab
  order).
- **What still fails** (23 files, each with its reason and what to do in the review console): a font with no free
  font of the same widths that also looks the same, on 12 files (Times-Roman drawing ≤ at the Symbol font's width,
  and Arial, Georgia and Times fonts whose letters looked different); math symbols whose fonts name them with
  private codes, on 4; the language of 3 files with almost no readable text; 2 files in PDF 2.0 (PDF/UA-1 is for
  PDF 1.x; the engine doesn't lower the version); 2 files whose font maps two letters to U+0000; and one table row
  whose cells have no position on the page. veraPDF only checks fonts and description languages for content in
  the tree, so repairing exposed a font problem in 1 file and an unknown language in 3 that were always there;
  these are recorded as exposed, not as regressions.
- **Frozen test split:** 64 of 69 test files clean (92.8%; 57 before ADR 18).
- **For the reviewer:** a median of 1 item per file (every new paragraph, guessed tag meaning, changed heading
  level and picture without a description), plus each unsure heading added from the author's paragraphs (next
  section).

### Headings inside the author's tags (city agendas, reports and notices)

Acrobat and Word tag many agendas and staff reports with every line as a paragraph, so a screen reader user can't
jump from item to item ([pilot review](docs/pilot-review.md), gap 2). The repair now reads how each of the author's
paragraphs looks (type size, bold by font or by Word's fill-and-stroke drawing, underline, italics, numbers,
capitals) and turns the ones that are headings on the page into headings, in place: every author tag, attribute
and description stays, list items stay list items with the heading inside them, and the unsure ones go to the
reviewer, who can keep or turn back each one ([ADR 19](docs/decisions/0019-headings-inside-author-tags.md)).

Measured 2026-12-21 with `eval/scripts/heading_eval.py` (results in `eval/results/headings.json`), veraPDF 1.30.4,
no Claude, against a hand key (`eval/headings/key.json`) written from the rendered pages of six City of Dublin
files: two planning commission agendas, a council agenda, a staff report and two notices, five of them from the
pilot review. "Test" files were keyed before the engine ran on them; "STAFF RECOMMENDATION:" labels and the closing
"Mission" line count neither for nor against.

| Files | Headings in the key | Found before | Found after | Added | Added that are wrong | At the key's level | Pages changed |
|---|---:|---:|---:|---:|---:|---:|---:|
| Dev (3) | 39 | 1 | 39 | 41 | 0 | 97.4% | 0 |
| Test (3) | 46 | 2 | 45 | 60 | 0 | 100% | 0 |
| **All (6)** | **85** | **3** | **84 (98.8%)** | **101** | **0** | **98.8%** | **0** |

- **No heading rule fails** after the engine on these files, and veraPDF rules failing went from 43 to 11 (the rest
  are the PDF/UA identifier, content outside the tags, and decoration and table rows inside the staff report's
  tags, which the open change on the remaining veraPDF failures is fixing). The one heading
  missed is text the author left out of the tags.
- **On the 370 tagged benchmark and wide-set files**, rerun on the same machine before and after this change:
  294 clean before and after, no file's failing rules changed, 0 pages changed and nothing of the author's lost.
  131 files got 321 headings, 111 of them unsure (most in the government slide decks of the wide set), which is
  what moves the wide set's median review items from 1 to 2. In a random sample of 60 of the 321, judged from
  their text, about 55 are plainly headings, 4 are doubtful (a journal's "COMMENT" kicker, a word from a diagram)
  and 1 is wrong (a date on a title slide).
- **Where the author already tagged headings** (three or more), only paragraphs in a style they used for a heading
  are added, at their level, plus a title in bigger type above their first one. Whole paragraphs an author tagged
  as headings are left as they are.

### Joined letters from Word ("ti" read as "Ɵ")

Acrobat's PDF maker puts Calibri's joined letters ("ti", "tt", "ft", "fl", "ff", "ffi") in a font of their own,
often with no entry in its text map, because Unicode has no character for "ti". A screen reader then takes the
glyph number as the character, and "Legislative" is read "LegislaƟve". The engine gives these glyphs their letters
in the text map, only where the file confirms the glyph: its width must fit its letters' widths in a Calibri font
of the same document (or the font's own map must agree on another joined letter). No glyph on the page changes.

Measured 2026-12-21 with `eval/scripts/ligature_eval.py` on the 159 government PDFs of usgpo/innovation (results
in `eval/results/ligatures.json`): 4 files had such fonts; 42 words read with a wrong character before, 0 after;
the 12 words the fix made are all real words ("legislative", "organizational", "participants", ...).

### Bullets from Symbol and Wingdings

Windows gives the characters of its symbol fonts private-use code points (U+F020 to U+F0FF), and Word writes
them into the text map, so a screen reader skips a list's bullets or reads "private use". The engine replaces
them with the real characters (•, ▪, ➢, ✓ ...) in the text map of fonts named Symbol or Wingdings, from the PDF
or from the font program itself when the PDF hides the name (Microsoft Print to PDF). Other icon fonts are left
alone. Measured 2026-12-21 with `eval/scripts/symbol_eval.py` on usgpo/innovation and the second pilot's batch
(`eval/results/symbols.json`): 29 of 177 files had such characters, 514 before and 10 after; the 10 left are
FontAwesome icons in two files.

### Blank lines and drawings in pieces, in files that already have tags

Two things in exported tags cost a screen reader user or a reviewer time without being wrong in veraPDF's
eyes. Word tags every empty line as a paragraph, so a reader hears "blank" between paragraphs; and drawings
pasted from design programs arrive with every stroke as its own figure, so the reviewer is asked to describe
hundreds of lines (984 on one slide of a Cheyenne presentation). The repair now turns paragraphs and headings
that hold nothing or only spaces into artifacts (the mark around the spaces changes, nothing on the page), and
joins sibling figures on a page that lie inside one another, or small pieces that touch, into one figure. Two
figures that each carry the author's description stay two.

Measured 2026-12-21 with `eval/scripts/repair_compare.py` (results in `eval/results/repair-blank-pieces.json`),
the repair before and after this change on the 131 tagged files of usgpo/innovation and the Cheyenne archive,
veraPDF 1.30.4 PDF/UA-1: 2,216 blank paragraphs taken out in 118 files; 1,194 picture pieces joined in 17 files,
so pictures to describe went from 1,865 to 671 and review items from 4,028 to 2,833; no rule newly failing in
any file, 5 files with fewer failing rules, and 0 pages that draw or render differently.

### Fonts that are not embedded

Measured 2026-12-20 by the full evaluation in CI (`.github/workflows/eval-full.yml`: `retag_eval.py`,
`structure_eval.py`, then `font_eval.py`; results in `eval/results/fonts.json`), veraPDF 1.30.4 PDF/UA-1, against
the same engine without this step. A font the file uses but doesn't carry fails veraPDF rule 7.21.4.1-1. The
engine now embeds a free font drawn to the same letter widths (Liberation Sans, Serif and Mono for Arial and
Helvetica, Times New Roman and Times, Courier New and Courier; Carlito for Calibri; Caladea for Cambria; SIL Open
Font License; then, as second choices, URW's Nimbus Sans, Roman and Mono, which have Adobe's own Helvetica,
Times and Courier widths, and Gelasio for Georgia, [ADR 18](docs/decisions/0018-remaining-verapdf-failures.md)),
only when every letter the file draws exists in it with exactly the width the file states, so no
letter moves. Then it renders every changed page before and after and compares each letter at its own size; a
font whose letters look different is put back ([ADR 11](docs/decisions/0011-embed-free-fonts.md)).

| Set | Fonts not embedded (files) | Clean files | Fonts embedded | Pages that look different | Pages with new letter outlines |
|---|---:|---:|---:|---:|---:|
| Already tagged (370) | 213 → 12 | 143 → 347 | 541 in 212 files | 0 | 392 |
| Untagged, tagged by the engine (124) | 26 → 0 | 82 → 110 | 31 in 27 files | 0 | 52 |

- **No new font rule failures** (TrueType encoding, widths, Unicode maps), no page with changed drawing
  operators, text identical.
- **Second choices used:** 22 fonts went to URW's Nimbus fonts (Times-Roman files that draw µ, which is narrower
  than in Liberation Serif; Helvetica-Oblique, whose slanted letters Liberation draws in Arial's italic shapes)
  and 2 to Gelasio. They are CFF fonts and are embedded as such.
- **Left as they were, with the reason in the review console:** Times-Roman in 3 files (µ is wider in Liberation
  Serif and ≤ has another width in Nimbus Roman), and 12 fonts put back by the letter check: Times-Roman in 3
  files (with Nimbus Roman something outside the letters changed), Arial in 3 files (Liberation's bullet is visibly smaller) and 6 Georgia fonts in 4 files (Gelasio's
  italic is shaped differently from what the viewer drew, and one period).
- **The letter check, tested against deliberately wrong swaps** (`eval/scripts/letter_check_eval.py`, 214 files):
  it catches 99.9% of bold-for-regular swaps, 99.7% of serif-for-sans swaps and of missing letters, 73.8% of
  italic-for-upright swaps, and 3.8% of look-alike letters (c for e), which the text check catches instead.
- **Speed:** embedding and the letter check take a median of 0.7 s per file (90th percentile 3.3 s, longest
  20 s), on top of the rest of the engine.
- A font that isn't embedded looks different in every viewer anyway (each draws its own substitute); after
  embedding, every viewer draws the same letters in the same places. The check compares with Chrome's PDF
  viewer (PDFium).

### Fillable forms (46 public forms)

Measured 2026-12-21 by the full evaluation in CI with the shipped table reader (`eval/scripts/forms_eval.py`, test
set and answer key in [eval/forms](eval/forms/README.md)), veraPDF 1.30.4 PDF/UA-1, no Claude. Each field gets a name from the label a
sighted person reads next to it (or keeps a meaningful name the author gave), each widget its own Form tag read
right after its label, and every page reads in structure order. The fields' values, flags, actions and
appearances are never changed ([ADR 15](docs/decisions/0015-forms.md)).

| Set | Files | No form rule failing: before → after | Fields | Sent to a person |
|---|---:|---:|---:|---:|
| US federal forms (VA and OPM; 20 tagged, 6 also with an XFA form) | 24 | 6 → 23 | 1,982 | 83 |
| The same kind of forms with tags and names stripped | 5 | 0 → 5 | 143 | 59 |
| pdf.js test forms | 11 | 0 → 5 | 171 | 96 |
| pdf-lib test forms | 4 | 0 → 4 | 67 | 21 |
| LibreOffice forms from the corpus | 2 | 0 → 2 | 15 | 3 |
| **All** | **46** | **6 → 39** | **2,378** | **262** |

- **Names checked by hand on 265 fields from 15 forms:** 169 right and sent out without review, 52 right and
  sent to a person, 33 wrong and sent to a person, **0 wrong without review**, and all 11 fields with no
  visible label sent to a person. A name goes to a person when its label was far, two labels were about as
  close, it looks cut short, several numbered labels or a list of codes were read together, it is a section
  heading, it sits under the field on a page that puts labels above, or the page's text doesn't read as words.
- **The form still works exactly as before:** 0 pages changed (drawing and pixels), 0 field dictionaries
  changed other than the name and the tree link, and filling every field with pypdf gives the same result before
  and after. No veraPDF rule newly fails on any file that comes out.
- **What still fails:** 4 pdf.js test files the engine can't tag (no text) get names but no Form tags; 2 have
  comment annotations (sticky notes, ink), which are not form fields; one pdf.js file (a prefilled 1040) gives
  no output. SF-52, whose fonts name every glyph by number, now gets a text map, reads as English and passes
  the final check; its 112 fields account for most of the rise in names sent to a person (80 of them).
- **Required fields:** when the page explains that an asterisk means required, or the label says "required",
  the name ends in "(required)". The field's own Required flag is never set, because it changes how the form
  submits.
- **Review:** unsure names (far or ambiguous labels, a label cut from a longer line, names guessed from the
  internal field name, no label at all) go to the review console's Form fields step, where a person can rename,
  confirm or mark a field required. A field with no name blocks approval.
- **Speed:** a median of 16 s per form on a CI runner for the whole pipeline with Docling and three veraPDF
  runs; the forms step itself takes a median of 0.1 s (longest 2.9 s).

### Word files (2,178 public files and a 120-file answer key)

Measured 2026-12-21 with LibreOffice 24.2 and veraPDF 1.30.4 PDF/UA-1, no Claude (`eval/scripts/word_eval.py`,
results in `eval/results/word.json`, [ADR 22](docs/decisions/0022-word-files.md)). The public files are
LibreOffice's Writer test files, mostly from real bug reports (1,759), and the Open XML SDK's test documents (419),
pinned by commit in `eval/word/manifest.json`.

| | Result |
|---|---:|
| Opened, checked and fixed | 2,094 |
| Refused with a clear message (Strict Open XML 67, macros 7, password 6, OpenDocument named .docx 2, damaged 2) | 84 |
| Crashes | **0** |
| Words changed by the fixes | **0** (2,093 files compared) |
| Files with an error-level finding (no alt text, no header row, no title, no language, unnamed form control) | 1,917 → 626 |
| Tagged PDFs passing every machine-checkable veraPDF rule, sample of 192: Word file exported as it came → after the fixes | **15 → 135** |
| PDFs that look exactly the same with and without the fixes | 189 of 192 |
| Check and fix / LibreOffice per file (median) | 0.01 s / 1.6 s |

- **What is left** needs a person or Claude: pictures without a description (365 files; the Claude step drafts
  them when a key is set, and 47 of the 57 PDFs that still fail do so mainly for that), tables whose first row
  doesn't read as a header (129), text too short to guess its language (113), unnamed form controls (58).
- **The 3 PDFs that look different:** a table that runs onto the next page now repeats its header row there, as
  Word does, which moves the lines after it.
- **Answer key (120 files made here):** every check right on every file (precision and recall 1.0 per rule),
  with look-alikes that are not problems (bold form labels, a one-row layout table, a first row of numbers,
  decorative pictures); fixes right in every file (100 tables, 55 titles, 53 languages, 56 sets of typed
  headings at the right levels). CI runs this set on every push.
- **Look unchanged:** headings get an outline level on the paragraph, not a new style, so they look as before;
  colours, link words, floating objects, tracked changes and typed lists are listed for the author, never
  changed. The PDF is LibreOffice's drawing of the Word file, so fonts and page breaks can differ a little from
  Word; the client's report says so.

### Engine settings fixes (352 files)

| Fix | Failing before | Passing after | Share |
|---|---:|---:|---:|
| Title in metadata (7.1-8, 7.1-9) | 210 | 210 | 100.0% |
| Display title (7.1-10) | 348 | 348 | 100.0% |
| Language of page text (7.2-34) | 344 | 340 | 98.8% |
| Language of metadata (7.2-33) | 171 | 167 | 97.7% |
| Tab order (7.18.3-1) | 104 | 104 | 100.0% |
| Marked as tagged (6.2-1) | 108 | 8 | 7.4% |

- Page content and extracted text were unchanged in **352 of 352** files; **0** files gained a failing rule.
- "Marked as tagged" is only set when the file already has a tag tree, so 100 untagged files stay failing on
  purpose until phase 2 adds tags. The 4 language misses are scans with no readable text; the engine sets no
  language rather than guess.
- 208 titles were derived from the first line or the file name and are flagged for the reviewer.
- Fixing all 352 files took 49 s on 4 CPU cores.

### Website

| Measure | Result | Target |
|---|---|---|
| axe (WCAG 2.1 A/AA + best practices), every page, desktop and phone, motion on and off | 0 violations | 0 |
| Lighthouse accessibility, every page | 100 | 100 |
| Lighthouse best practices | 100 | ≥ 90 |
| Lighthouse performance (mobile, simulated) | 100 | |
| Largest contentful paint, simulated slow 4G (Lighthouse's default) | 0.76 s | < 2.5 s |
| Largest contentful paint, applied slow 4G and 4x slower CPU, landing page | 1.46-1.48 s (was 1.49 s) | < 2.5 s |
| Cumulative layout shift | 0 | < 0.1 |
| Total blocking time | 50-110 ms | INP < 200 ms |
| Landing JavaScript sent before any interaction, gzipped | 138.8 KiB on 2026-12-23 (was 145 KiB) | ≤ 150 KiB |
| Landing fonts | 40 KiB, one file (was 51 KiB, two files) | |
| Checker time per file in Node (median / 90th percentile) | 52 ms / 139 ms | |

Speed is measured in CI on every pull request: Lighthouse 13.9 runs three times per page and the table shows
the median. CI fails if largest contentful paint goes over 2.5 s, if the landing page sends more than 150 KiB of
JavaScript, or if `scripts/landing-weight.mjs` finds more than 145 KiB in the built page. Phase 1 recorded an LCP
of 2.8 s, but the same Lighthouse settings in CI measured the phase 1 code at 0.76 s (simulated) and 1.49 s
(applied throttling). My best guess is a slower measuring machine, because simulated LCP grows with the CPU
time Lighthouse observes; the 2.8 s could not be reproduced.

### Online flow (one machine)

| Measure | Result |
|---|---|
| Files sent, fixed, approved and downloaded with reports and batch ZIP | 18 of 18 (13 PDFs and a ZIP of 5) |
| Worker time per file in the Docker image, tables read by Docling, CI runner (median / slowest) | 18.8 s / 20.0 s |
| Worker time per file with SLANet-plus for tables, 3 CPU cores (median / slowest) | 5.5 s / 6.0 s |
| Files left after the deletion date passed and the janitor ran | 0 |
| Upload page: axe, Lighthouse accessibility, LCP, CLS | 0 violations, 100, 0.76 s, 0.003 |

Measured on 2026-12-20 with `deploy/smoke_test.py`: in CI, the whole Docker stack (`deploy/compose.yaml`) on a
GitHub runner, with Docling loading its table models for each file; and on a 4 vCPU machine with the worker
held to 3 cores, Postgres, Redis, RQ and the real veraPDF, where tables used SLANet-plus because PyTorch couldn't
be installed there. Without Docling, most of each file's time goes to veraPDF (before and after) and the
page-by-page comparison that proves nothing looks different. CI runs the stack check on every pull request.

Clients take turns in the queue: one file per client in turn, the client served longest ago first, so a town that
sends 200 files can't hold back another town's single file; the place in line a client sees counts the same way
([runbook](docs/runbook.md#limits-crashes-and-load)).

A client with an email address gets one plain message when every file of a batch is done: how many are ready,
how many a person held back, and the upload page's address, with no access code or download link in it. It is
sent through any mail service's SMTP server set on the server (the owner's choice; off until then), and tested
with a fake mail server ([runbook](docs/runbook.md#messages-when-a-batch-is-done)).

### Safety, crashes and load (one machine)

Measured 2026-12-20 on a 4-core, 15 GB CPU-only machine running the services of `deploy/compose.yaml` directly:
Postgres 16, Redis 7, one API process, one RQ worker held to 3 cores, the janitor, the real veraPDF and Docling
(PyTorch from PyPI, as its CPU-only index was out of reach there; the image uses the CPU build). Load and crash
tests use `deploy/load_test.py` through the HTTP API, as clients would.

| Measure | Result |
|---|---|
| 16 hostile files (inflating bombs, giant pages and pictures, deep nesting, loops, scripts, damage) | each ends with a plain status; the 3 bombs are refused at intake in under 1 s (before: a 2 MB file ran past 400 s and 4 GB, enough to kill the worker) |
| 4 clients sending 43 files at once (30 benchmark papers, the 4 public documents, four 50-page reports, 5 hostile files) | 43 of 43 finished, 0 errors: 39 waiting for review, 4 refused in plain words (3 bombs, 1 password) |
| Throughput on that mix | 172 files and 988 pages an hour; engine time per file median 6.3 s, 95th percentile 121 s, slowest 158 s (a 50-page report) |
| API while the worker was busy | 1,862 client calls: median 7 ms, 95th percentile 20 ms, slowest 198 ms; `/healthz` 95th percentile 3 ms, 0 failures |
| Peak memory during the load test | worker (with the file's child and veraPDF) 2,606 MB of its 4 GB, API 138 MB, Redis 13 MB |
| One long file at a time (benchmark pages joined), time and peak memory | 50 pages: 138 s, 2.1 GB (before: 4.0 GB, past the worker's limit); 200 pages, tagged: 324 s, 2.4 GB (before: stopped at the limit); 400 pages, 170 MB: 480 s, 3.1 GB, close to the 3.2 GB limit |
| Worker killed (SIGKILL) in the middle of a file | the janitor put the file back in line; all 3 files of the batch were waiting for review 150 s later |
| Redis emptied with 2 files waiting | both put back in line and fixed (65 s with the wait set to 30 s; 10 minutes by default) |
| Hostile files in the browser checker | the 3 bombs stop in about 1 s (before: over 6 GB); agreement with veraPDF unchanged at 97.3%, same speed |

What each limit is and the test behind it: [docs/security.md](docs/security.md).

### Tests

- Engine: 471 pytest tests, ruff, mypy strict. 20 are for Word files: refused files (macros, entities, old and
  password-protected files, OpenDocument), each check and its look-alikes, fixes that keep every word and every
  untouched part, schema order, header rows, headings, drafted descriptions, reviewer edits, the tagged PDF from
  LibreOffice, the pipeline, and the online flow from upload to both downloads. 10 are for repeated pictures: sizes, colours, shapes, words inside,
  another client's file, decoration and the reviewer's picks; 5 for fair turns between clients in the queue; 3 for
  the read-aloud view. Tests that run the real veraPDF include the whole pipeline on an
  untagged sample (clean output, identifier added), on both tagged showcase reports, and on two federal forms
  (no form rule failing after). 23 tests are for scans: what counts as a scan, the text layer changing no pixel
  and no drawing operator, words landing where they were read on pages turned 0, 90, 180 and 270 degrees, the
  tags and review notes on scanned pages, another tool's text layer kept, a reviewed plan put back without
  reading again, and real OCR on a scanned sample, a sideways page and a noisy fax.
- Checker and website: 133 Vitest tests, among them the prototype samples, the built-in samples, the honest score and regression files
  for the backup reader (the encrypted House report, Korean AES-256, veraPDF's security tests, a cut-off file).
- Wide test set: CI runs the checker on all 1,518 files and fails on any crash, hang or wrong result.
- Browser: Playwright tests on desktop and a Pixel 7 viewport: axe on every page, upload, password-protected
  file, keyboard-only use, the reduce-motion switch, system reduced motion, content without JavaScript, no
  sideways scrolling, 44 px tap targets, a full walk through the review console with axe on every step, and
  using one picture's description for its copies, in the same file and in another.
- Safety and recovery: 53 engine tests on files built by `engine/tests/hostile.py` (bombs, nesting, loops,
  scripts, damage), the child-process limits, crash recovery, a lost queue, upload links, cleanup and unsafe
  settings, and 6 checker tests on the same kinds of file. CI also audits every locked package for known
  vulnerabilities.
- Online flow: 21 engine tests (access links, other clients' files, ZIP bombs and fake PDFs, limits, the pause
  switch, deletion by date) and browser tests of the upload page with axe on every state. CI also runs the
  whole Docker stack: 18 files through upload, queue, fix, review, download and deletion.
- Site crawler: 10 engine tests on a local test town (extensionless CivicPlus and agenda links, a gzipped sitemap
  named in robots.txt, Crawl-delay, a 429 with Retry-After, an endless calendar, a deep chain, a sign-in link,
  a form that must never be sent, robots.txt that closes the site or fails, private addresses, other sites' PDFs,
  copies of one file, ZIPs per batch and a pilot client's batches within its daily limit).
- Guides: Vitest checks every guide (metadata, table of contents against its headings, sources over https,
  links between guides, structured data, sitemap, no "compliant" or "guarantee"); Playwright checks each page's
  section links, structured data and canonical link, and that the sitemap and robots.txt list the guides.
- Website on Cloudflare ([ADR 23](docs/decisions/0023-website-as-files-on-cloudflare.md)): the site's browser tests
  and five more run on the exported files in Cloudflare's local runtime (security headers on every page, real
  404s for pages that aren't open, caching, the real address in links, the checker under the security policy).
  118 passed on 2026-12-23, desktop and phone, and the same 118 on https://readablepdfs.com. 7 Vitest tests
  cover the header rules.
- Pricing page: 35 Vitest tests (the settings check, the estimate to the cent, hidden until published, no
  payment wording, no "compliant" or "guarantee"); Playwright checks that it is a 404 and unlinked while hidden,
  and, in a second build with example values, axe, the estimator and the email link.
- Evaluation in CI: the samples, six synthetic documents and the two tagged showcase reports run through the
  engine on every push; CI fails if any page changes, the clean rate drops below 80%, or a repair loses any of
  the author's structure or descriptions or makes a rule fail.

## Guides

Ten plain-language guides at `/guides`, written for the people most likely to need help: councils, school
districts, libraries, special districts, nonprofits and small businesses. Each one links to the rule or standard
it explains, shows the date its facts were checked, says what automated tools can't check, and ends with the free
checker. None of them says a file is "compliant" or gives legal advice (a test enforces the wording).

| Guide | For |
|---|---|
| [What makes a PDF accessible: a plain checklist](apps/web/src/app/guides/accessible-pdf-basics/page.mdx) | anyone who publishes PDFs |
| [The ADA Title II web rule and your PDFs](apps/web/src/app/guides/ada-title-ii-pdf-rules/page.mdx) | state and local governments (deadlines 26 April 2027 and 26 April 2028) |
| [Old PDFs and the ADA Title II exceptions](apps/web/src/app/guides/ada-title-ii-old-pdfs/page.mdx) | public bodies with large archives |
| [WCAG, PDF/UA, Section 508 and the EAA](apps/web/src/app/guides/pdf-accessibility-standards/page.mdx) | anyone working out which rules apply |
| [How to check a PDF for accessibility](apps/web/src/app/guides/check-pdf-accessibility/page.mdx) | staff who publish PDFs |
| [How to make an accessible PDF from Word](apps/web/src/app/guides/accessible-pdf-from-word/page.mdx) | Word users |
| [Alt text for pictures and charts in PDFs](apps/web/src/app/guides/pdf-alt-text/page.mdx) | writers and designers |
| [Accessible tables in PDFs](apps/web/src/app/guides/accessible-pdf-tables/page.mdx) | anyone publishing budgets and data |
| [Scanned PDFs and OCR](apps/web/src/app/guides/scanned-pdf-accessibility/page.mdx) | offices that scan |
| [Accessible PDF forms](apps/web/src/app/guides/accessible-pdf-forms/page.mdx) | anyone publishing forms |

How the topics were chosen and checked: [decision 13](docs/decisions/0013-guides.md). Every guide has its own
title, description, canonical link and schema.org data, and is listed in `/sitemap.xml`. Set
`NEXT_PUBLIC_SITE_URL` to the real domain before launch, so canonical links and the sitemap use it.

## Pricing page

`/pricing` shows the pilot prices since 2026-12-23 ([decision 25](docs/decisions/0025-pilot-from-the-owners-pc.md)).
Every price and plan detail is a setting in [`apps/web/src/content/pricing.ts`](apps/web/src/content/pricing.ts). With
`publish: false` the page answers "not found", and no menu, footer link or sitemap entry points to it.

![The pricing page: two prices per page, a free first file, and an estimate for 120 pages](docs/media/pricing.png)

- **What it shows:** a price per page in one to four steps (priced like tax brackets, so a bigger order never
  costs more per page), the minimum order, extras for scanned pages and pages with form fields, a free first
  file if you offer one, when files are ready, an estimator that works out an order's price as you type, what
  every file gets, short answers to common questions, and an email link to ask for a quote. There are no payment
  buttons and no payment provider.
- **Change a price:** edit the settings, run `pnpm --filter web pricing:check`, then publish the site.
- **Tested on every change:** a check rejects missing values, unknown currencies, fractions of a cent, steps out
  of order or getting dearer, bad email addresses and the words the site never uses; the estimate is tested to the
  cent. CI also rebuilds the site with example values (`PRICING_PREVIEW=1`, marked "Example prices, not real
  ones" and kept out of search) and runs axe, the browser tests (estimator by keyboard, no JavaScript, 44 px tap
  targets, no sideways scrolling) and Lighthouse (accessibility 100, LCP under 2.5 s) on the page.

Why it works this way: [decision 20](docs/decisions/0020-pricing-page.md).

## Run it

```bash
make install        # pnpm install + uv sync (Node 22, pnpm 10, Python 3.12, uv)
make dev            # website on http://localhost:3000, engine API on http://localhost:8000
make test           # engine, checker and browser tests
make verapdf        # veraPDF CLI from Maven Central (Java 17+, Maven)
make eval-small     # the CI evaluation subset
make fix PDF=my.pdf # tag or repair one file: writes my-fixed.pdf and my-plan.json
```

Full evaluation: `eval/scripts/fetch_benchmark.sh` (1.4 GB) then `make eval`. Settings and Docker are in
[docs/runbook.md](docs/runbook.md). No API key is needed: without one, files are still tagged and the reviewer
writes the alt text. With `ANTHROPIC_API_KEY` in the worker's environment, Claude drafts alt text (within the
spending caps `A11Y_CLAUDE_MAX_USD_PER_FILE` and `A11Y_CLAUDE_MAX_USD_PER_DAY`) and checks reading order on pages
where the layout and the file disagree. The review console is at `/review` and needs
`A11Y_REVIEWER_TOKEN`.

## Layout

```
apps/web     Next.js site: landing page, checker (Web Worker), ten guides, privacy policy, terms, pricing page (hidden until
             prices are set), upload page, review console
engine       FastAPI API, RQ worker, pipeline stages, structure engine, veraPDF and Claude wrappers
eval         dataset scripts, results, thresholds checked in CI
deploy       one-server stack (Docker Compose, Caddy), smoke test, load test
docs         architecture, decisions, learning guide, runbook, server runbook, disclaimer
reference    the first prototype, read-only
```

- [Architecture](docs/architecture.md) and [decisions](docs/decisions/)
- [Deploy the website on Cloudflare](docs/deploy-cloudflare.md),
  [deploy on one Hetzner server](docs/deploy-hetzner.md) and [security and reliability](docs/security.md)
- [Learning guide](docs/LEARNING_GUIDE.md)

## Versions checked on 2026-12-20

Next.js 16.5, React 19.3, Tailwind 4.3, Radix (switch 1.4, accordion 1.3), Lenis 1.3, Motion 15,
wrangler 4.177 (added 2026-12-23), pdf.js 6.5 (the prototype used 3.11), pdf-lib 1.17, FastAPI 0.168, RQ 3.1, pikepdf 10.18, pypdf 7.4,
anthropic 2.23, pdfminer.six 20260107, pypdfium2 5.15, Pillow 13, veraPDF 1.30.4, Docling 2.159 with
docling-ibm-models 4.0, PyTorch 2.16 (CPU build), ONNX Runtime 1.32, Tesseract 5.5 through tesserocr 2.13 with
the tessdata_fast 4.1.0 models, PaddleOCR PP-OCRv5 Latin recognition and PP-OCRv3 detection as ONNX run by
RapidOCR 1.4.4, LibreOffice 24.2 (Word to tagged PDF). TypeScript stays on 5.9
because the Next.js toolchain doesn't support the TypeScript 7 native compiler yet. Layout comes from the PDF's
own text instead of PaddleOCR for born-digital files ([ADR 8](docs/decisions/0008-layout-from-the-pdf-text.md));
tables use Docling and SLANet-plus ([ADR 11](docs/decisions/0011-tables-on-cpu.md)); scanned pages are read by
Tesseract, and by PaddleOCR where Tesseract is unsure ([ADR 16](docs/decisions/0016-ocr-on-cpu.md)).

### Pilot review (fresh town documents)

[docs/pilot-review.md](docs/pilot-review.md) walks the whole service as a town clerk would: 17 fresh council and
planning files from two cities (ordinances, agendas, staff reports, a form, scans and two web pages saved as
`.pdf`), through upload, queue, fix, review, reports and download, with every gap ranked by what it would cost a
pilot. Fixed from it: failed files now reach the reviewer ("Clients waiting to hear from you"), image-only scans
no longer fail the run, the client report lists title and language fixes and explains what still fails in plain
words, Word ordinances keep their list labels, hanging lines and centred capital titles, and titles that Word
wrote by itself are replaced. The ranked backlog and what to build next are at the end of that page.

### Competitors

[docs/competitors.md](docs/competitors.md) compares the service with Acrobat, Adobe's auto-tag API, the AWS and
Code for America open-source tools, Allyant (CommonLook), Equidox, PREP, TabNav, SecureScan, EqualWeb,
accessiBe and manual vendors: how each works, public prices, speed and claims, and the gaps they show (the site
inventory below came from it).

### Inventory of a town's PDFs

`a11y-engine inventory` lists the PDFs on a town's website (from a sitemap, pages or a list of links), sorts them
by kind, and says for each whether it has tags, a title and a language, how many pages are scans, its date
against the ADA Title II date (for the archive exception), and a plain verdict. It writes an accessible HTML page,
a CSV and JSON, reads politely (robots.txt, one request a second, public addresses only) and checks each file
in a limited child process ([runbook](docs/runbook.md#inventory-of-a-towns-pdfs)).

### Every PDF on a client's website

`a11y-engine crawl www.example-town.gov` finds every PDF a website links to from its address alone and turns the
list into batches for the upload, check and fix flow: ZIPs the upload page takes, or a pilot client's batches on
the server ([ADR 21](docs/decisions/0021-site-crawler.md), [runbook](docs/runbook.md#every-pdf-on-a-clients-website)).
It reads robots.txt and its sitemaps, then the site's pages nearest first, one request a second or slower if the
site asks, only GET, never a sign-in page; links without `.pdf` (CivicPlus Document Center, agenda systems) are
asked once what they are and don't use the page budget. Other sites' PDFs are listed but left out unless named.
On synthetic towns with a known answer (real sites were out of reach from the build machine) it found every
reachable PDF, against 8 to 26% for the earlier sitemap-and-home-page finder and about half for a crawler that
knows PDFs only by `.pdf`; a 1,717-page town took 2,267 requests, 38 minutes at one a second
(`eval/scripts/crawl_eval.py`).

## Not done yet

Body paragraphs that an author tagged as headings (left as they are), handwriting on scans, a description
of its own for a picture inside a scanned page, bold text on scans (OCR gives no weight), table tags for files
that already have tags but none for their tables, Form tags on files that can't be tagged (pages with no text)
and comment annotations, same-width fonts for symbol fonts (and Arial's bullet), letters for math fonts with
private glyph names (a person names them for now), alt text quality measured by a person, accounts and Supabase (the online flow
uses access links and local storage behind interfaces Supabase can fill), fair turns between clients in the
queue (one worker takes files in the order they came), .doc, Excel and PowerPoint files, descriptions for EMF
and WMF pictures in Word files, a public server for the engine (it runs on the owner's PC for the pilot, [guide](docs/run-on-your-pc.md)), online payments,
a "paste your website" box for clients (the crawl is an owner's command for now) and a first crawl of a real town site.

## License

MIT, see [LICENSE](LICENSE).
