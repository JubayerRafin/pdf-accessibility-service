# PDF accessibility service

A free PDF accessibility checker that runs in the browser, and the first part of a fix engine that repairs PDFs
for screen readers with a person reviewing every fixed file.

- **Checker:** 25 automated checks, each explained in plain words with how to fix it. The file is read on the
  visitor's device and never uploaded; the page's security policy blocks sending it anywhere.
- **Engine:** FastAPI service with a fixed ten-stage pipeline. Phase 1 fixes document settings (title,
  language, display title, tab order) and validates every output with veraPDF.
- **Measured:** the checker agrees with veraPDF on **97.3%** of 3,929 file-rule pairs from 352 public PDFs, and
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

- Engine: 52 pytest tests (96% line coverage), ruff, mypy strict. One test runs the real veraPDF.
- Checker: 26 Vitest tests on the prototype samples, the built-in samples, the honest score and regression files
  for the backup reader (the encrypted House report, Korean AES-256, veraPDF's security tests, a cut-off file).
- Wide test set: CI runs the checker on all 1,518 files and fails on any crash, hang or wrong result.
- Browser: 30 Playwright tests on desktop and a Pixel 7 viewport: axe on every page, upload, password-protected
  file, keyboard-only use, the reduce-motion switch, system reduced motion, content without JavaScript, no
  sideways scrolling, 44 px tap targets.

## Run it

```bash
make install        # pnpm install + uv sync (Node 22, pnpm 10, Python 3.12, uv)
make dev            # website on http://localhost:3000, engine API on http://localhost:8000
make test           # engine, checker and browser tests
make verapdf        # veraPDF CLI from Maven Central (Java 17+, Maven)
make eval-small     # the CI evaluation subset
```

Full evaluation: `eval/scripts/fetch_benchmark.sh` (1.4 GB) then `make eval`. Settings and Docker are in
[docs/runbook.md](docs/runbook.md). No API keys are needed for phase 1; the Claude API key only matters once
judgment steps are switched on, and goes in the worker's environment (`ANTHROPIC_API_KEY`).

## Layout

```
apps/web     Next.js site: landing page, checker (Web Worker), guide template
engine       FastAPI API, RQ worker, pipeline stages, veraPDF wrapper, Claude wrapper
eval         dataset scripts, results, thresholds checked in CI
docs         architecture, decisions, learning guide, runbook, disclaimer
reference    the first prototype, read-only
```

- [Architecture](docs/architecture.md) and [decisions](docs/decisions/)
- [Learning guide](docs/LEARNING_GUIDE.md)

## Versions checked on 2026-12-20

Next.js 16.5, React 19.3, Tailwind 4.3, Radix (switch 1.4, accordion 1.3), Lenis 1.3, GSAP 3.15, Motion 15,
pdf.js 6.5 (the prototype used 3.11), pdf-lib 1.17, FastAPI 0.168, RQ 3.1, pikepdf 10.18, pypdf 7.4,
anthropic 2.23, veraPDF 1.30.4. TypeScript stays on 5.9 because the Next.js toolchain doesn't support the
TypeScript 7 native compiler yet. PaddleOCR layout detection is planned for phase 2 and isn't installed yet.

## Not done yet (phase 2)

OCR for scanned pages, layout detection, building the tag tree, Claude-drafted alt text and reading-order
checks, the guided review screen, a rendered visual diff, Supabase Storage and Postgres wiring, and payments.

## License

MIT, see [LICENSE](LICENSE).
