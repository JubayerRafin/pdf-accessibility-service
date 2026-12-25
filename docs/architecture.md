# Architecture

Two products share one repository:

1. **Checker** (`apps/web`): a free website that checks a PDF in the visitor's browser. Nothing is uploaded.
2. **Fix engine** (`engine/`): a service that repairs PDFs so screen readers can use them, with a person
   reviewing every fixed file before it is delivered.

```mermaid
flowchart LR
  subgraph Browser["Visitor's browser"]
    UI["Next.js page\n(landing, checker, guides)"] -->|"file bytes\n(postMessage)"| W["Web Worker\npdf.js + pdf-lib\n25 checks"]
    W -->|report| UI
    UI -->|"HTML report /\nprint to PDF"| R[(Report file)]
  end
  subgraph Engine["Fix engine (Docker, non-root)"]
    API["FastAPI\nquote · upload URL · jobs · review · download"] --> Q[(Redis queue)]
    Q --> WK["RQ worker"]
    WK --> P["Pipeline\nintake → baseline → text layer → layout → judgment →\nstructure → settings → validate → review → deliver"]
    P --> V["veraPDF CLI\nPDF/UA-1"]
    P -. "judgment calls, when a key is set\n(JSON schema)" .-> C["Claude API\nvia JudgmentClient"]
    API --> DB[("Jobs table\nSQLite / Postgres\nno file contents")]
    WK --> S[("Object storage\nsigned URLs")]
  end
  UI -. "phase 2: order a fix" .-> API
  H["Human reviewer"] -->|"approve / reject"| API
```

## Checker

- `src/lib/checker/structure.ts` reads the file structure with pdf-lib: tags, role map, headings, tables, lists,
  annotations, form fields, fonts, security settings.
- `src/lib/checker/structure-pdfjs.ts` is the backup when pdf-lib can't open a file (encryption it can't
  decrypt, damaged cross-reference data): the same facts through pdf.js's public API, with tab order reported
  as not checked. For encrypted files pdf-lib can open, text strings come from pdf.js, which decrypts them.
- `src/lib/checker/content.ts` reads the page content with pdf.js: text, pictures, and which drawing operations
  sit outside tagged or artifact marked content.
- `src/lib/checker/safety.ts` runs first, on the pdf-lib parse: page and picture sizes and how far each page's
  drawing instructions inflate, so a file built to freeze the tab is refused in a second. The page stops a
  worker that makes no progress for a minute ([ADR 17](decisions/0017-limits-and-isolation.md)).
- `src/lib/checker/checks.ts` turns those facts into 25 checks with a status (pass, warn, fail, not applicable,
  could not check), a plain-language detail, and why/how copy from `copy.ts`.
- The same module runs in a Web Worker in the browser and in Node for tests and evaluation.
- The page's Content Security Policy only allows connections back to the same site (`connect-src 'self'`), so
  the page cannot send a file anywhere else.

## Engine

- Code decides the flow; every stage has the same interface (`Stage.run(ctx) -> StageResult`).
- Stages: **intake**, **baseline** (veraPDF), **text layer** (OCR on CPU for pages that are pictures of text:
  Tesseract first, PaddleOCR where Tesseract is unsure, written as an invisible text layer that changes no
  drawing operator or pixel; [ADR 16](decisions/0016-ocr-on-cpu.md)), **layout** (blocks, roles,
  reading order from the PDF's own text; [ADR 8](decisions/0008-layout-from-the-pdf-text.md); tables found and read on
  CPU by Docling, each grid checked against SLANet-plus, and filled with the page's own text,
  [ADR 11](decisions/0011-tables-on-cpu.md)), **judgment**
  (Claude alt text drafts and reading-order check, only when a key is set), **structure** (the tag writer;
  [ADR 9](decisions/0009-structure-plan-and-proof.md)), **settings** (font Unicode maps first, then empty glyphs
  for letters a subset font lacks, title, language, DisplayDocTitle, MarkInfo, tab order, layer names, same-width
  free fonts for fonts the file doesn't carry; [ADR 11](decisions/0011-embed-free-fonts.md),
  [ADR 18](decisions/0018-remaining-verapdf-failures.md)), **validate** (drawing operators unchanged, pixels unchanged
  except letter outlines of embedded fonts, checked letter by letter, text unchanged or improved by font maps,
  veraPDF again, no newly failing rules, PDF/UA identifier only when nothing else
  fails), **review** and **deliver**.
- Files that already have tags are **repaired**: the author's tree is kept and what is missing is added
  (content outside the tree, links, standard meanings for custom types, description placeholders, heading
  levels, note IDs, table rows that don't line up, cells and list bodies PDF/UA asks for; ADR 18), or **rebuilt** from scratch when the tree holds under half of the text and has no tables
  or notes ([ADR 10](decisions/0010-repair-existing-tags.md)). Paragraphs the author left plain that look like
  headings on the page (bigger type, bold or underlined numbered or capital lines) become headings inside the
  author's tags, the unsure ones for the reviewer to keep or turn back
  ([ADR 19](decisions/0019-headings-inside-author-tags.md)). If a repair would make a check fail, the
  file goes out with settings fixes only and says why.
- Fillable form fields are named and tagged in the settings stage, after the font maps
  ([ADR 15](decisions/0015-forms.md)): each field gets a name from its visible label (or keeps a meaningful one
  the author gave), each widget its own Form element right after its label, and pages read in structure order.
  The fields' values, flags, actions and appearances are never changed. Unsure names go to the reviewer.
- Scans are tagged once their text layer is in place; a scanned page that could not be read (no OCR models,
  time budget used up) leaves the file untagged with the reason, and it still gets the settings fixes.
- The job table stores status, counts and stage summaries only. Before/after values (such as a derived title)
  live in a per-job report object that follows the file retention rules.
- **Word files** ([ADR 22](decisions/0022-word-files.md), `engine/src/a11y_engine/word/`): intake opens a .docx
  with limits (no macros, no DTDs), checks it with the rules of Microsoft's Accessibility Checker, fixes what is
  safe without changing the look (outline levels for typed headings and skipped levels, header rows, title,
  language, picture descriptions from the Claude step when a key is set), and turns the fixed file into a tagged
  PDF with LibreOffice in the job's sandbox. That PDF then runs through every stage above. The reviewer's Word
  edits go into the .docx and the PDF is made again from it; the client gets both files.
- Downloads unlock only after a person approves the job. Originals are deleted when the review is recorded;
  outputs and reports expire after 7 days (`a11y-engine purge`).
- `llm/client.py` wraps the Claude API: model per step from settings (default `claude-opus-5-5`), PDF text
  wrapped as data, JSON schema output validated again with Pydantic, and one log line per call with model,
  tokens, cost and time per page. Claude never decides that a file passes. Each call is priced first and
  checked against a per-file and a per-day cap (`llm/budget.py`); API failures leave the placeholder.
  `structure/judgment.py` drafts picture descriptions for untagged and tagged files; every draft is an open
  review item ([ADR 14](decisions/0014-alt-text-drafts.md)).

## Where the website runs

- **Cloudflare, as plain files** (`pnpm build:cloudflare`, `apps/web/wrangler.jsonc`): the landing page, checker
  and guides, with no server code. Without an engine address `/upload` and `/review` don't exist. See
  [ADR 23](decisions/0023-website-as-files-on-cloudflare.md) and [deploy-cloudflare.md](deploy-cloudflare.md).
- **The engine's server** (`next start` in Docker): the same pages next to the API, for one-machine setups.
- Both send the security headers in `apps/web/src/lib/site-headers.ts`.

## Online flow for pilot clients

- **Upload page** (`apps/web/src/app/upload`): signs in with an access link, sends PDFs, Word files (.docx) or a
  ZIP of them straight to
  signed upload links with progress, then follows the batch every 5 seconds and announces changes to screen
  readers. Its security policy allows connections only to its own site and the engine.
- **Client routes** (`engine/src/a11y_engine/client_api.py`, `/v1/client/*`): batches, upload links,
  registering an upload (a PDF or a Word file becomes one job; a ZIP is opened with limits and each PDF or Word
  file in it becomes a job),
  status with the place in the queue, and links to the fixed file (for a Word file also the fixed .docx), its
  report and a ZIP of the batch. Every
  route checks that the batch or file belongs to the caller.
- **Report** (`client_report.py`): what changed, the automated checks before and after, that the pages look
  the same, what a person still has to check, and the deletion date; HTML served with a policy that runs
  nothing.
- **Deletion**: each job carries its deletion date; the janitor (`a11y-engine purge --every 3600`) deletes
  every file past it and keeps a deletion log without names.
- **One machine**: `deploy/compose.yaml` runs Caddy, the website, the API, one worker, the janitor, Postgres and
  Redis. See [ADR 12](decisions/0012-online-flow.md) and [deploy-hetzner.md](deploy-hetzner.md).

## Targets and how they are measured

| Target | Measured by | Phase 1 result |
|---|---|---|
| Checker agrees with veraPDF on shared rules ≥ 90% | `eval/scripts/agreement.py` | see README |
| Settings fixes move title, language, display-title rules from fail to pass | `eval/scripts/settings_fix_eval.py` | see README |
| Settings fixes never change page content or text | drawing-operator diff, pixel diff and text diff per file | see README |
| Tagging: 80% clean veraPDF rate on simple born-digital files | `eval/scripts/structure_eval.py` (gate set) | 85.4% (82 of 96) |
| Tagging: zero visual change | operator diff and PDFium pixel diff on every page | 0 pages changed |
| Repair of existing tags: zero visual change, no author structure or description lost, no new failing rule | `eval/scripts/retag_eval.py` | see README |
| Heading F1 ≥ 0.85, reading order tau ≥ 0.90 | synthetic Word-style set with known structure | 1.0 and 1.0 |
| Headings added inside author tags: recall and precision against a hand key, no page changed | `eval/scripts/heading_eval.py` (6 city files) | see README |
| Lighthouse accessibility 100, axe 0 violations on every page | `lighthouserc.json`, `e2e/site.spec.ts` | see README |
| LCP < 2.5 s, CLS < 0.1, landing JS ≤ 150 KiB gzipped | Lighthouse in CI (mobile, simulated and applied slow 4G), `scripts/landing-weight.mjs` | see README |
