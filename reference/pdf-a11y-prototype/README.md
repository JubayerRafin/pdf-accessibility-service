# PDF accessibility checker, prototype (Dec 19, 2026)

Read-only copy of the first prototype. The production checker lives in apps/web/src/lib/checker.


Browser-only: pdf.js 3.11.174 (text, pictures, title, metadata; isEvalSupported off) and pdf-lib 1.17.1
(catalog, tag tree, role map, annotations, form fields), loaded from jsDelivr. The file never leaves the device.

## Checks (weight in score)
Tagged 25, real text vs scanned 20, alt text on figures/formulas 15, language 10, title 8 (warns if it looks
like a file name), headings 6, text maps to real letters 5, title shown 4, form field descriptions 4,
heading order 3, table header cells 3, bookmarks for 20+ pages 3, tab order on pages with annotations 2,
standard tag names 2. Pass = full, warn = half, fail = 0, n/a excluded. Score capped at 49 if untagged or scanned.

## Test results (tests run in Node and in jsdom through the real page code)
| Sample | Score | Result |
|---|---|---|
| 1 tagged report (LibreOffice, PDF/UA option) | 100 | all checks pass |
| 2 tagged, picture without description | 85 | alt text fails, rest pass |
| 3 untagged report | 46 | no tags, title not shown, picture/headings fail |
| 4 scanned (image only) | 9 | no text, no tags, no language |
| 5 25-page untagged form | 33 | title looks like file name, no bookmarks, tab order, 1 of 2 fields no description |
| 6 password protected (password: secret) | n/a | "needs a password" message |
| not a PDF | n/a | "could not be opened as a PDF" |
| built-in samples (in page) | 100 / 27 | good / broken |

## Not checked yet
Reading order, quality of alt text, colour contrast, complex tables, link tags, nested lists,
full PDF/UA (veraPDF checks ~100 machine rules). Encrypted files: values of Lang/Alt can't be decoded
(presence only). pdf.js runs on the main thread; checks the first 150 pages for text and pictures.

## Run tests
cd test && npm install && npm install jsdom@24 && node run.js ../src/core.js ../samples/*.pdf && node ui.js
(ui.js and mk.js have absolute paths from the build session; adjust them.)
