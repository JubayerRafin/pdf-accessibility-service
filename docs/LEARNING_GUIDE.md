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
- **The redesign (ADR 24)**: the first design was dark, technical and led with test scores; its buyers are town
  clerks. The new one is black on yellow, puts the free checker first and offers a quote where problems are
  found. Because every page reads the same colour settings, one block of CSS restyled the whole site. Yellow is
  only ever a background: black on it has 13:1 contrast, yellow text on white would be unreadable. In an
  interview: a design is judged by who has to trust it, and test numbers belong where people look for proof.
- **Focus after an async result**: focus used to move one animation frame after the result was set, which could
  be before React had drawn it. It now moves in an effect, after the draw; a test with frames switched off
  failed before the fix.
- **Motion budget (before the redesign, which removed GSAP and the tag scene)**: GSAP loads only when the tag scene nears the viewport, Lenis after the browser is idle,
  Motion with the first result. Landing JS went from 262 KB to 163 KB gzipped.
- **Speed pass**: Lenis now loads on the first scroll, wheel, tap or key press instead of when the browser is
  idle; the motion switch is a native `<button role="switch">` instead of Radix; header links are plain `<a>`
  (no router code or background prefetches); the results UI uses `React.lazy` instead of `next/dynamic`. Landing
  JS went from 163 KiB to 145 KiB. The fonts (Geist then, Schibsted Grotesk now) are Latin-only subsets with weights 400-700
  (`scripts/subset-fonts.sh`), 139 KiB down to 51 KiB.
- **Reduced motion**: system setting or a remembered switch; a tiny script in `<head>` applies it before first
  paint. Only transform and opacity animate. Text is never hidden waiting for a scroll; the scene's SVG is
  decorative (`aria-hidden`) and its three steps are plain text.
- **Accessibility tests**: Playwright runs axe (WCAG 2.1 A/AA + best practices) on every page, on desktop and a
  phone viewport, with and without reduced motion; keyboard-only use; no sideways scrolling; 44 px tap targets.
  Lighthouse accessibility must be 100 in CI.

**Say it:** "An accessibility product has to be accessible itself, so the CI fails on a single axe violation."

### Hosting it (ADR 23)

- **What:** the site is exported as plain files and served by Cloudflare; no server code runs.
- **Why:** every page is the same for everyone and the checker runs in the browser, so a server would only add
  cost, limits and things to patch. Cloudflare's own Next.js route (vinext) is in beta.
- **Trade-off:** no server features, and two things Next.js did for me became my job. Security headers: they
  come from one TypeScript file that feeds both Next.js and Cloudflare's `_headers`. 404s: an exported "not
  found" page is a normal file that would be served as 200, so the build deletes those files.
- **The subtle bug I avoided:** Cloudflare joins headers when two rules match a page, and a browser obeys both of
  two joined security policies, so the upload page would have been cut off from the engine.

**Say it:** "I looked at what the site needs at request time, which is nothing, so I removed the server. Then I ran
the same browser tests on the files in Cloudflare's runtime, because the privacy promise depends on a header."

## 6. The engine (`engine/`)

- **Pipeline as fixed stages** (`pipeline/`): code decides the order; each stage returns a `StageResult`. A
  crash inside a stage becomes a generic "Internal error (TypeError)" so no PDF text leaks into logs.
- **Settings fixes** (`pdf/settings_fix.py`) with pikepdf: title (keeps a good one; otherwise the first line of
  page 1, otherwise a cleaned file name, both flagged for review; "Microsoft Word - …" titles count as
  missing), language (script detection plus stopwords;
  if unsure, it sets nothing, because a wrong language is worse than none), DisplayDocTitle, MarkInfo (only if a
  tag tree exists: never claim tags that aren't there), tab order on pages with annotations. With no language,
  the title goes in the Info dictionary only: an XMP title without a language breaks rule 7.2-33.
- **Validation**: drawing operators (with marked content taken out) and PDFium-rendered pixels must be
  identical; text must be identical, or better where font maps were added; veraPDF runs again; any rule that
  newly fails stops the job.

### Phase 2: tagging (`structure/`)

- **Two readings, lined up** (`content.py`): pikepdf gives the operators the writer will copy; pdfminer.six
  gives each character's position, font and Unicode. Both count the same content operators (text, paint,
  XObject, inline image), so character *n* belongs to operator *k*. If the counts differ on a page, the page is
  reported, not guessed.
- **Layout** (`layout.py`): lines from overlapping character heights, paragraphs from small gaps and the same
  style (split at first-line indents), headings by size and weight against the body size, lists by bullets and
  numbers (a label set apart by a tab, such as "a." or "Section 1.", stays with its text, and an item keeps
  its hanging lines), centred capitals at body size as headings the reviewer confirms, figures from images and from dense groups of drawn lines (charts), headers and footers by repeating in
  the page margins. Heading levels follow the size ranking, then the PDF/UA rule: first heading H1, no skipping.
- **Reading order** (`order.py`): XY-cut that cuts beside wide blocks first, then column gaps (both sides need
  at least two blocks and half the height), then rows. The file's own drawing order is a second signal; their
  Kendall tau flags pages for careful review. A main column beside a narrow sidebar (a CV, a newsletter) is
  itself wider than 60% of the text, so its paragraphs used to be taken for full-width titles and the page was
  read across both columns. Now the page is cut into columns when nothing crosses the gap, the file draws one
  side and then the other, and the two sides don't line up in rows. A schedule with times on the left does line
  up, so it is still read row by row.
- **Wrapped bullets** (`layout.py`, `_item_goes_on`): some lists have no hanging indent, so an item's second line
  starts right under its bullet, where a new paragraph would. The line belongs to the item when the sentence is
  still open and it starts in lower case, or when its first word had no room on the line before.
- **Spaces that aren't in the file** (`readaloud.py`, `_spaced`): many PDFs hold no space at the end of a line; they
  only move to the next one. PDF readers work the space out from the letters' positions, so the read-aloud view does
  the same. It leaves out the space after a hyphen, between Chinese or Japanese lines, and before small raised or
  lowered letters (H2O). The file itself isn't changed.
- **Plan** (`plan.py`): one JSON document that Claude, the reviewer and the writer all work on. A reviewer can
  change roles, levels, order and alt text, and split a block between two of its lines or join it again. Every
  operator stays in exactly one block, so no edit can lose content.
- **Writer** (`writer.py`): only adds BDC/BMC/EMC around existing operators, the tag tree, parent tree, link
  tags (OBJR) and bookmarks. Sequences never straddle a text object, a path or the file's own marked content.
- **Existing tags** (`tree.py`, `retag.py`): read the author's tree (role map, which element owns which marked
  content, descriptions), then repair it in place: decoration outside the tree becomes an artifact, real text
  outside it becomes a paragraph next to its neighbour, links join the tree, custom types get a standard meaning,
  pictures without a description get the placeholder. Rebuild only when the tree holds under half of the text and
  has nothing we can't make again (tables, notes). See ADR 10. Form fields are named and tagged
  afterwards in their own step (ADR 15).
- **Headings inside author tags** (`tag_headings.py`): Acrobat-tagged agendas come with every line a `P`. The
  engine reads how each of the author's paragraphs looks (size, bold by font or by Word's fill-and-stroke trick,
  underline, italics, numbering, capitals), decides which are headings and at what level, and retypes them in
  place (`P` to `H3`, or an `H3` inside a list item body). Unsure ones go to the reviewer. See ADR 19.
- **Fonts** (`pdf/fonts.py`): ToUnicode maps from the encoding the file states, plus a table of TeX math glyph
  names. One checked guess: glyphs named only by number ("G36") are read through the TrueType standard glyph
  order, and kept only if the text then reads as words.
- **Missing fonts** (`pdf/embed_fonts.py`, ADR 11): a font the file uses but doesn't carry (Times, Helvetica,
  Arial, Times New Roman, Courier, Calibri, Cambria) gets a free font drawn to the same widths (Liberation,
  Carlito, Caladea), but only if every letter the file draws exists in it and has exactly the width the file
  states, so no letter can move. Then `letter_check` in `structure/verify.py` renders each changed page before
  and after and compares every letter at its own size (ink, shape, lean); a font whose letters look different
  is put back. Try it: `eval/scripts/letter_check_eval.py real` shows what the engine embeds and gives up on.
- **What is left after that** (ADR 18): every remaining veraPDF failure on the benchmark was grouped by rule and
  cause, and each cause got a fix only if the page stays pixel-identical and nothing of the author's is lost.
  Subset fonts missing a space glyph get an empty one with the stated width (`pdf/font_programs.py`; a missing
  glyph draws an empty .notdef anyway). Standard fonts fall back to URW's Nimbus fonts, which have Adobe's exact
  Times and Helvetica widths, and Georgia gets Gelasio. Author tables whose rows don't line up get a ColSpan
  for one-cell rows and empty cells placed by position for short rows; stray children of rows and list items
  get the TD or LBody PDF/UA asks for (`structure/repair_rules.py`). Whatever still fails gets a plain reason in
  the review console (`pipeline/explain.py`).
  **Say it:** "I measured what was left, grouped it by cause, and fixed only the causes I could prove don't
  change the page. For the rest, the reviewer gets the reason instead of a red number."
- **Scanned pages** (`ocr/`, ADR 16): a page with almost no real text and a picture over half of it is a
  scan. It is rendered at 300 dpi and read by Tesseract; if Tesseract's confidence is low (noisy faxes, forms),
  PaddleOCR reads it again. The words go in as an invisible text layer: text render mode 3, a one-glyph font
  that encloses no area, drawn after the page's own content. The validate step takes exactly those operators
  out again and requires the original ones, byte for byte. From then on the page is tagged like any other: the
  scanned picture becomes a background artifact, and words read with low confidence are flagged for the
  reviewer. Try it: `eval/scripts/ocr_eval.py --small` scans our own documents and scores what comes back.
- **Judgment** (`judgment.py`): Claude drafts alt text from a crop of the picture and the text around it
  (title, section heading, caption, text before and after), and checks reading order on pages where the two
  order signals disagree. It names the picture's kind first: decorative pictures become artifacts, charts and
  diagrams get a long description after the short alt, pictures of text get their words. Tagged files get
  drafts too. Every call is priced before it is sent against a per-file and a per-day cap (`llm/budget.py`).
  All of it is drafts for the reviewer. Off without a key (ADR 14).
- **Review** (`review.py`, `apps/web/src/components/review`): six steps in the PAVE 2.0 order; each edit writes
  the file again from the original and validates it. Approval waits for every picture description. Failed
  runs and files not released are listed too, because their clients were told someone would contact them.
- **Split** (`split_block` in `review.py`, `SplitBlock.tsx`): a bold line directly above a paragraph of the same
  size is often read as one block, so the heading is lost, and veraPDF can't see that. The reviewer picks the
  line where the first part ends. The engine reads the lines again from the original and shares out the
  operators. If one operator draws both sides of the cut, it refuses instead of guessing. "Undo split" joins the
  parts again. Trade-off: reading the file again takes a few seconds, but it works for files already waiting,
  and the stored plan stays small.
  **Say it:** "Automatic rules can't tell that a heading is missing. A person sees it, and one click fixes it
  without touching how the page looks."

**Say it:** "The engine never redraws anything. It only adds labels around what is already drawn, and it proves
that with an operator diff and a pixel diff on every page."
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
- *How do you stop the API bill from running away?* Every call is priced before it is sent, from the text
  length and the picture size, and the estimate is reserved against a cap per file and a cap per day that all
  workers share through a locked ledger file. The real cost from the API's usage replaces the estimate. Over a
  cap, pictures keep the placeholder and the reviewer writes them.
- *How do you stop prompt injection from PDF text?* The text is wrapped as data, output must match a JSON
  schema, and the model can't change the flow or approve a file.
- *Why not a layout model like PP-DocLayoutV3?* For born-digital files the PDF already says where every
  character is and in which font; a model would re-guess that from pixels with about 1 GB of dependencies.
  Scans get their text from OCR first (ADR 16), and then the same layout code works on the OCR text.
- *Why two OCR engines?* Tesseract is the most accurate and lightest on typed pages but falls apart on noisy
  faxes; PaddleOCR v5 is twice as good there but sometimes misses a line on clean pages. Tesseract's own
  confidence decides when PaddleOCR reads a page again, so typed scans pay for one engine only.
- *How can added text not change the page?* It is drawn in render mode 3 (invisible) with a glyph that
  encloses no area, after the page's own content; the check takes exactly those operators out and compares the
  rest byte for byte, and compares the rendered pixels.
- *How do you know tagging changed nothing visible?* Every page is compared twice: drawing operators with
  marked content removed must match byte for byte, and PDFium renders must match pixel for pixel.
- *Why is the clean rate not 100%?* The remaining failures are fonts: some files don't embed their fonts, and
  some math fonts use glyph names with no standard meaning. Embedding a substitute font would change the look,
  so the engine reports these instead.
- *Why repair existing tags instead of tagging again?* Most exported files have a tree that is right about
  99% of the text and wrong at the edges. Tagging again (what Acrobat's Autotag does) throws away the author's
  tables and descriptions, which the engine can't recreate. Repair keeps them and fixes the edges.
- *What would you do next?* Turning InDesign styles that look like headings into headings, form fields,
  describing pictures inside scans, and measuring alt text quality with a person rating Claude's drafts.

## The pilot: prices, legal pages and the engine on a PC

- **What it does.** The site publishes prices, a privacy policy and terms. Clients email files, and one script
  (`deploy/pc.ps1`) runs the server's Docker stack on the owner's PC, open to that computer only.
- **Why.** It costs nothing to run while there are few clients, and there is no public upload endpoint to defend.
- **The interesting part.** A privacy policy can drift from what the code does. Here one constant, `AI_DRAFTS`,
  writes the policy's AI paragraph, and the start script refuses an API key while it is false. CI tests the refusal.
- **Trade-offs.** The PC must be on, email limits file size, and one person's review time is the bottleneck.
- **In an interview.** "I reused the production stack with a small override file instead of building a second,
  weaker local mode, because untrusted PDFs need the same sandbox wherever they are opened." See ADR 25.

## The "See it work" page

- **What it does.** `/see-it-work` plays what a screen reader gets from three public PDFs, before and after the
  fix, and marks each line in a transcript and on the page picture.
- **Why.** A buyer can hear the difference in a minute, without the engine being online.
- **Trade-offs.** It uses saved sound files, so it sounds the same on every device but must be made again when a
  file changes. It is not a recording of a named screen reader, and the page says so.
- **In an interview.** "The spoken lines come from the file's own tags by fixed rules, the same for both versions,
  so the demo can't flatter the fix." See [see-it-work.md](see-it-work.md).

## Making the site sell, not just work

- **What it does.** Every guide ends with an offer to do the work, quote emails open with the questions already in
  them, shared links show a picture, and a wrong address leads back to the checker.
- **Why.** People from search engines land on a guide, not on the home page, and an empty email costs one more round
  of questions before a price.
- **Something learned.** Next.js doesn't pass a layout's share picture down to a page with its own `openGraph` block.
  A test that fetches every page found it.
