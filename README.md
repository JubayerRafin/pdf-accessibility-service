# PDF accessibility service

A free PDF accessibility checker that runs in the browser, and a fix engine that tags PDFs for screen readers
with a person reviewing every fixed file.

- **Checker:** 25 automated checks, each explained in plain words with how to fix it. The file is read on the
  visitor's device and never uploaded; the page's security policy blocks sending it anywhere.
- **Engine:** FastAPI service with a fixed ten-stage pipeline. It tags untagged born-digital PDFs (headings,
  paragraphs, lists, figures, links, bookmarks, headers and footers as decoration), fixes document settings and
  font text maps, proves that no page looks different, and validates every output with veraPDF. A review console
  walks a person through each file before it goes back.
- **Measured:** **78 of 92 (84.8%)** simple born-digital files pass every machine-checkable veraPDF PDF/UA-1
  rule after the engine, with **0 pages** that look or draw differently; the checker agrees with veraPDF on **97.3%** of 3,929 file-rule pairs from 352 public PDFs, and
  reads the structure of every one of 1,518 files in a wider test set that a PDF reader can open, or gives a
  clear message (password, too large, damaged).

> Automated checks find common problems. They can't tell whether a file is accessible to every reader:
> reading order, the quality of picture descriptions, colour contrast and meaning still need a person to check.

## Demo

![Checking a 25-page form, opening a problem, then the tag scene](docs/media/demo.gif)

Full-quality recordings: [desktop (MP4)](docs/media/demo-desktop.mp4) · [phone (MP4)](docs/media/demo-phone.mp4)

| Desktop report | Phone report | Reduced motion |
|---|---|---|
| ![Report for an untagged PDF on desktop](docs/media/desktop-report.png) | ![Report on a 390 px wide phone](docs/media/phone-report.png) | ![The tag scene shown in its final state with reduced motion on](docs/media/reduced-motion-scene.png) |

The reduced-motion capture shows the scroll scene as a still picture: with the system setting or the
"Reduce motion" switch on, there is no smooth scrolling, no scroll animation and nothing waits for a scroll.

## Real public PDFs, before and after

Four public-domain documents from the U.S. Congress, run through the engine with no Claude API key, before the
review by a person that every file gets. Every page looks exactly the same after the fix (0 pixels changed).

| Document | Checker score | veraPDF rules failing | What a person still checks |
|---|---:|---:|---|
| Meeting agenda, March 2024, untagged | 41 → 97 | 6 → 0 | make the title and "Agenda" headings, nest the sub-items |
| Meeting agenda, December 2026, untagged | 43 → 100 | 9 → 2 | words with a broken "ti" ("Legisla ve"), two section headings, the title |
| Clerk of the House report, already tagged | 66 → 85 | 11 → 5 | picture and link descriptions, the title, 4 fonts not embedded |
| Data governance excerpt, already tagged | 86 → 97 | 9 → 5 | link descriptions, heading levels, footnote IDs |

The engine doesn't redo existing tags yet, so the two tagged files only got settings fixes. No file here got a
picture description from the engine: without a Claude API key a tagged picture gets the placeholder
"Description needed", which a person must replace before approval. The files, the full list of what a person
still has to check, and how to run it again are in [docs/showcase](docs/showcase/).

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
before approval). Of the 352 benchmark files, 252 already have tags; redoing existing tags is a later phase, so
they are not in this table. "Simple born-digital" means untagged, no form fields, text on every page and every
font embedded: the engine never embeds a font, because a substitute font could change the look.

| Set | Untagged files | Tagged by the engine | Clean in veraPDF | Gate set clean | Pages that changed |
|---|---:|---:|---:|---:|---:|
| Synthetic Word-style documents (agendas, minutes, policies, reports, notices, newsletters) | 24 | 24 | 24 | 24 / 24 | 0 |
| Benchmark: papers with links | 66 | 66 | 45 | 45 / 51 | 0 |
| Benchmark: papers with tables | 27 | 26 | 8 | 8 / 16 | 0 |
| Prototype samples | 4 | 1 | 1 | 1 / 1 | 0 |
| Benchmark: semantic tagging | 4 | 0 | 0 | none | 0 |
| **Gate set (all of the above)** | | | | **78 / 92 (84.8%)** | **0** |

- **Zero visual change, proven per page:** drawing operators with the added tags taken out are byte-identical
  to the original, and PDFium renders are pixel-identical, on every page of every tagged file. Text is identical,
  or better where the engine added font text maps.
- **Median failing veraPDF rules per file: 12 before, 0 after.** What still fails: the PDF/UA identifier on 39
  files (it is only added when nothing else fails), fonts that are not embedded on 25, math fonts whose glyph
  names have no standard Unicode meaning on 13, and the language of one file with no readable text.
- **Frozen test split** (never used for tuning): 10 of 13 gate files clean (77%). The number is small, and the
  misses are the same font problems.
- **Structure on the synthetic set**, whose source is known: heading detection F1 1.0, heading levels 100%
  right, reading order Kendall tau 1.0 (targets 0.85 and 0.90). These are simple one-column documents; the
  benchmark has no labels for headings or order, so those numbers are not measured on papers yet.
- **Not tagged and said so:** 3 files already partly tagged, 3 with form fields, 1 scan, 1 password-protected.
- **Tables** are tagged as paragraphs for now (table tags are phase 3); pages that look like tables are
  flagged "possible table" for the reviewer. Charts drawn with lines become one figure with their axis labels
  inside; shaded rows and boxes behind text stay background, and sentences over a chart stay text. Any figure
  that covers over 40% of a page or holds more than 40 letters is flagged for a person to check.
- **Speed:** the engine's own work (layout, tags, fonts, settings) takes a median of 0.09 s per page on the
  Word-style set and 0.56 s on papers, on one CPU core. With three veraPDF runs per file (before, after, and the
  identifier check), a file takes 8 to 15 s per page here; veraPDF's Java start-up is most of that.
- **138 figures** across the tagged files are waiting for alt text from a person, or from Claude when a key is
  set. Alt text quality is not measured yet: it needs a person to rate the drafts.

Run it on one file: `make verapdf`, then `make fix PDF=path/to/file.pdf`.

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
| Landing JavaScript sent before any interaction, gzipped | 145 KiB (was 163 KiB) | ≤ 150 KiB |
| Landing fonts | 51 KiB (was 139 KiB) | |
| Checker time per file in Node (median / 90th percentile) | 52 ms / 139 ms | |

Speed is measured in CI on every pull request: Lighthouse 13.9 runs three times per page and the table shows
the median. CI fails if largest contentful paint goes over 2.5 s, if the landing page sends more than 150 KiB of
JavaScript, or if `scripts/landing-weight.mjs` finds more than 145 KiB in the built page. Phase 1 recorded an LCP
of 2.8 s, but the same Lighthouse settings in CI measured the phase 1 code at 0.76 s (simulated) and 1.49 s
(applied throttling). My best guess is a slower measuring machine, because simulated LCP grows with the CPU
time Lighthouse observes; the 2.8 s could not be reproduced.

### Tests

- Engine: 80 pytest tests (92% line coverage), ruff, mypy strict. Two tests run the real veraPDF, one of them
  the whole pipeline on an untagged sample (clean output, identifier added).
- Checker: 26 Vitest tests on the prototype samples, the built-in samples, the honest score and regression files
  for the backup reader (the encrypted House report, Korean AES-256, veraPDF's security tests, a cut-off file).
- Wide test set: CI runs the checker on all 1,518 files and fails on any crash, hang or wrong result.
- Browser: Playwright tests on desktop and a Pixel 7 viewport: axe on every page, upload, password-protected
  file, keyboard-only use, the reduce-motion switch, system reduced motion, content without JavaScript, no
  sideways scrolling, 44 px tap targets, and a full walk through the review console with axe on every step.
- Evaluation in CI: the samples and six synthetic documents run through the engine on every push; CI fails if
  any page changes or the clean rate drops below 80%.

## Run it

```bash
make install        # pnpm install + uv sync (Node 22, pnpm 10, Python 3.12, uv)
make dev            # website on http://localhost:3000, engine API on http://localhost:8000
make test           # engine, checker and browser tests
make verapdf        # veraPDF CLI from Maven Central (Java 17+, Maven)
make eval-small     # the CI evaluation subset
make fix PDF=my.pdf # tag one file: writes my-fixed.pdf and my-plan.json
```

Full evaluation: `eval/scripts/fetch_benchmark.sh` (1.4 GB) then `make eval`. Settings and Docker are in
[docs/runbook.md](docs/runbook.md). No API key is needed: without one, files are still tagged and the reviewer
writes the alt text. With `ANTHROPIC_API_KEY` in the worker's environment, Claude drafts alt text and checks
reading order on pages where the layout and the file disagree. The review console is at `/review` and needs
`A11Y_REVIEWER_TOKEN`.

## Layout

```
apps/web     Next.js site: landing page, checker (Web Worker), guide template, review console
engine       FastAPI API, RQ worker, pipeline stages, structure engine, veraPDF and Claude wrappers
eval         dataset scripts, results, thresholds checked in CI
docs         architecture, decisions, learning guide, runbook, disclaimer
reference    the first prototype, read-only
```

- [Architecture](docs/architecture.md) and [decisions](docs/decisions/)
- [Learning guide](docs/LEARNING_GUIDE.md)

## Versions checked on 2026-12-20

Next.js 16.5, React 19.3, Tailwind 4.3, Radix (switch 1.4, accordion 1.3), Lenis 1.3, GSAP 3.15, Motion 15,
pdf.js 6.5 (the prototype used 3.11), pdf-lib 1.17, FastAPI 0.168, RQ 3.1, pikepdf 10.18, pypdf 7.4,
anthropic 2.23, pdfminer.six 20260107, pypdfium2 5.15, Pillow 13, veraPDF 1.30.4. TypeScript stays on 5.9
because the Next.js toolchain doesn't support the TypeScript 7 native compiler yet. Layout comes from the PDF's
own text instead of PaddleOCR for born-digital files ([ADR 8](docs/decisions/0008-layout-from-the-pdf-text.md));
a layout model is still the plan for scans and tables.

## Not done yet

Redoing files that already have tags, table tags, OCR for scanned pages, form fields, embedding missing fonts
without changing the look, alt text quality measured by a person, Supabase Storage and Postgres wiring, and
payments.

## License

MIT, see [LICENSE](LICENSE).
