# Learning guide

Written so I can explain every part of this project in an interview. Each section: what it does, why it
works this way, the trade-offs, and a short answer I can give out loud.

## 1. The problem

Blind and low-vision people use screen readers, which read a PDF through its **tags**: a hidden tree that says
"this is a heading, this is a list, this picture means X". Most PDFs have no tags, or broken ones. In the US,
the ADA Title II rule requires state and local governments to meet WCAG 2.1 AA for web content, PDFs
included, from April 26, 2027 (50,000+ people) or April 26, 2028 (smaller bodies). The EU's European
Accessibility Act applies to many companies.

**Say it:** "A PDF is drawing instructions. Accessibility needs a second, semantic layer on top. My project
checks for that layer and, in the next phase, builds it."

## 2. PDF internals you need

- **Catalog**: the root dictionary. Holds `/Lang`, `/MarkInfo` (is it tagged?), `/StructTreeRoot` (the tag
  tree), `/ViewerPreferences` (show the title?), `/Metadata` (XMP), `/Outlines` (bookmarks), `/AcroForm`.
- **Content streams**: operators like `Tj` (show text) and `re f` (fill a rectangle). Tagged content is wrapped
  in marked-content sequences: `/P <</MCID 3>> BDC ... EMC`. The MCID links the content to an element in the
  tag tree. Decoration is wrapped in `/Artifact BMC ... EMC` so screen readers skip it.
- **Structure elements**: dictionaries with `/S` (the role, like `H1` or `Figure`), `/K` (children: elements,
  MCIDs or object references), `/Pg` (page), `/Alt` (description).
- **Role map**: custom role names must map to standard ones. PDF/UA-1 builds on PDF 1.7, so PDF 2.0 names
  like `Aside` are not standard there. That one fix raised the roles check from 88.5% to 100% agreement.

## 3. The checker (`apps/web/src/lib/checker`)

- `structure.ts` walks the tag tree with an explicit stack (no recursion, so a 200,000-node tree can't blow the
  call stack), counts headings, figures without alt text, tables without header cells, lists that aren't built
  from list items, and records which MCIDs and annotations the tree points to.
- `content.ts` uses pdf.js's operator list. It keeps a stack of marked-content sequences and counts drawing
  operations that are neither inside an MCID sequence nor inside an Artifact. It also collects the MCIDs used on
  each page. The checker then compares page MCIDs with tree MCIDs to find **orphaned** content, which is what
  veraPDF rule 7.1-3 catches. Adding that raised agreement on 7.1-3 from 45% to 97%.
- `checks.ts` turns facts into 25 results with plain-language copy. Score: weighted pass = 1, warn = 0.5,
  fail = 0; capped at 49 when the file has no tags, no text, or blocks screen readers.

**Trade-off:** in-browser checking means no uploads (privacy) but fewer rules than veraPDF. I measured the cost
of that trade-off instead of guessing: 97.3% agreement on the rules both test.

**Say it:** "I treat veraPDF as ground truth and measure my checker against it on a public benchmark with a
frozen test split, so I can show where it agrees and where it can't."

## 4. Privacy as an enforced property

The page says the file never leaves the device. That is backed by the Content Security Policy
`connect-src 'self'`: even a bug or a third-party script could not send the file to another site.

## 5. The website

- Next.js 16 App Router, static pages, Tailwind 4 design tokens in the `@theme` block of `apps/web/src/app/globals.css`, Radix for the switch and accordion.
- **Motion budget**: GSAP loads only when the tag scene nears the viewport, Lenis after the browser is idle,
  Motion with the first result. Landing JS went from 262 KB to 163 KB gzipped.
- **Speed pass**: Lenis now loads on the first scroll, wheel, tap or key press instead of when the browser is
  idle; the motion switch is a native `<button role="switch">` instead of Radix; header links are plain `<a>`
  (no router code or background prefetches); the results UI uses `React.lazy` instead of `next/dynamic`. Landing
  JS went from 163 KiB to 145 KiB. The Geist fonts are Latin-only subsets with weights 400-700
  (`scripts/subset-fonts.sh`), 139 KiB down to 51 KiB.
- **Reduced motion**: system setting or a remembered switch; a tiny script in `<head>` applies it before first
  paint. Only transform and opacity animate. Text is never hidden waiting for a scroll; the scene's SVG is
  decorative (`aria-hidden`) and its three steps are plain text.
- **Accessibility tests**: Playwright runs axe (WCAG 2.1 A/AA + best practices) on every page, on desktop and a
  phone viewport, with and without reduced motion; keyboard-only use; no sideways scrolling; 44 px tap targets.
  Lighthouse accessibility must be 100 in CI.

**Say it:** "An accessibility product has to be accessible itself, so the CI fails on a single axe violation."

## 6. The engine (`engine/`)

- **Pipeline as fixed stages** (`pipeline/`): code decides the order; each stage returns a `StageResult`. A
  crash inside a stage becomes a generic "Internal error (TypeError)" so no PDF text leaks into logs.
- **Settings fixes** (`pdf/settings_fix.py`) with pikepdf: title (keeps a good one; otherwise the first line of
  page 1, otherwise a cleaned file name, both flagged for review), language (script detection plus stopwords;
  if unsure, it sets nothing, because a wrong language is worse than none), DisplayDocTitle, MarkInfo (only if a
  tag tree exists: never claim tags that aren't there), tab order on pages with annotations.
- **Validation**: content-stream hashes and extracted text must be identical; veraPDF runs again; any rule that
  newly fails stops the job. On 352 benchmark files: title and display-title rules fixed in 100% of failing
  files, page-text language in 98.8%, zero files with changed content, zero regressions.
- **API**: quote, signed upload URL (HMAC over method, key and expiry), job create, status, review, download.
  Download is locked until a person approves.
- **Claude wrapper**: model per step from config, PDF text as data, JSON schema output validated twice,
  refusal fallbacks, cost and time per page logged. Tested with a fake client.

**Say it:** "The model only makes judgment calls with a strict schema; code controls the flow, veraPDF and a
person decide whether a file is done."

## 7. Evaluation

- Dataset: CC0 PDF-Accessibility-Benchmark pinned to a commit, 352 unique files after de-duplication by hash,
  20% frozen test split chosen by hash.
- Metrics: per-check agreement with veraPDF, plus "only my checker flags" and "only veraPDF flags" counts, which
  show whether a check is too strict or too lenient.
- Known gaps: alt-text check warns when pictures exist but none is tagged as a figure (veraPDF doesn't);
  unicode check measures broken characters rather than missing ToUnicode maps (83% agreement).

## 8. Questions I should be ready for

- *Why not just run veraPDF in the browser?* It's Java; shipping it via WebAssembly would be heavy, and the
  checker is meant to be instant. The server-side engine does use veraPDF.
- *How do you stop prompt injection from PDF text?* The text is wrapped as data, output must match a JSON
  schema, and the model can't change the flow or approve a file.
- *What would you do next?* Layout detection (PP-DocLayoutV3), tag tree building, OCR for scans, the guided
  review screen, and a rendered visual diff.
