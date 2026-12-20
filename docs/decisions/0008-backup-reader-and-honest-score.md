# 8. A backup structure reader, and a score that never counts what wasn't checked

Date: 2026-12-20 · Status: accepted

**Context.** A public US House report (InDesign, linearized, RC4 encryption with only an owner password,
compressed object streams) scored 100, "Few common problems found", while veraPDF found 8 failing rules and no
tags. pdf-lib cannot decrypt, so the encrypted object streams looked empty and loading failed. Ten structure
checks became "Could not check", and the score simply left them out, so three passing text checks made 100.
On a wider test set of 1,518 public and generated files, 55 files hit the same gap and all of them still got a
score; 16 of those scores were 90 or more.

**Decision 1: honest score.** A check that couldn't run stays in the total and earns nothing, so a score is a
floor and can only be lower than the real one. There is no score at all when a core check (tagged, text layer,
permissions) couldn't run or more than 20% of the weight couldn't run. Whenever anything couldn't run, the grade
says so ("... in the 98% that could be checked"), the page says how many checks didn't run and lists them under
Worth checking, and the downloaded report does the same. This follows what automated accessibility tools do with
results they can't decide: axe-core reports them as "incomplete" for a person to review and never as passes, and
WCAG-EM reports "cannot tell" rather than a pass.

**Decision 2: pdf.js as the backup reader.** When pdf-lib can't open a file, the structure is read through
pdf.js's public API (`getStructTree`, `getMarkInfo`, `getMetadata`, `getViewerPreferences`, `getPermissions`,
`getAnnotations`, and fonts from the operator list). pdf.js already opened the file for the text checks, handles
every encryption kind, compressed object streams and damaged cross-reference tables, and costs no extra
download. For encrypted files pdf-lib can open, pdf-lib still reads the tags and page settings, and the text
strings it can't decrypt (language, picture and link descriptions, title) come from pdf.js.

Limits, all reported as "Could not check" rather than guessed: pdf.js doesn't expose a page's tab order, so that
check is not checked on files only pdf.js can read; it builds the tag tree page by page, so tags with no content
on any page (an empty list, an unmapped tag with no text) are not seen.

**Options weighed.** `@cantoo/pdf-lib` (MIT fork of pdf-lib with decryption) opens the showcase file and keeps
every check, but adds about 614 KB minified to the checker and still fails on damaged files; a WebAssembly
engine (PDFium, MuPDF) reads everything but adds megabytes, and MuPDF's AGPL license doesn't fit an MIT
project. pdf.js covers all files pdf-lib can't, for 0 KB.

**Measured.** On the benchmark (352 files) nothing changed: pdf-lib reads every file, agreement stays 97.3%.
Reading all 352 with the backup alone agrees with veraPDF on 96.2% of pairs, so the backup is nearly as accurate.
On the wide test set, files whose structure couldn't be read went from 55 to 0; see docs/corpus.md.
