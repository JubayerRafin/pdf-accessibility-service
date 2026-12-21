# 22. Word files: checked and fixed in the .docx, then made into a tagged PDF with LibreOffice

Date: 2026-12-21 · Status: accepted

**Context.** Clients keep their documents in Word and publish them as Word files or as PDFs saved from Word.
Competitors (TabNav, accessiBe) take Word files and we took only PDFs ([competitors](../competitors.md)). A
client with a .docx had to save it as PDF first, which often throws away what Word knew (headings, the
header row of a table, picture descriptions), and then pay us to rebuild it. Fixing the Word file itself fixes
the source: the next PDF the client saves from it is better too. Everything must run on the same CPU server
(4 vCPU, 8 GB, one job at a time with 3 cores and 4 GB), with licenses that allow commercial use.

**Options looked at.**

| Part | Option | Result |
|---|---|---|
| Read and fix the .docx | **lxml on the package's XML (BSD), already installed with Docling** | Exact control: picture descriptions and the decorative mark, header rows, outline levels, title and language, in the order Word's schema wants; parts we don't change are copied byte for byte. No new package. |
| | python-docx (MIT) | Doesn't expose alt text, the decorative mark, header rows or outline levels, so every fix would be raw XML anyway; one more package. |
| | docx4j (Apache-2.0, Java) | Complete, but a second Java stack beside veraPDF for what lxml does. |
| | Aspose.Words | Has accessibility features; commercial, per-server licence. Not tested. |
| | Microsoft's Accessibility Checker | The reference for the rules, but only inside Office on Windows or Mac; no server use. Its rules are the list we check ([Microsoft's rules](https://support.microsoft.com/en-gb/accessibility/office-accessibility/rules-for-the-accessibility-checker)). |
| Word to tagged PDF | **LibreOffice headless (MPL-2.0), PDF export with "Tagged PDF" and "PDF/UA" on** | Tested here: headings by outline level, lists, tables with TH cells from Word's header row, pictures with their alt text, decorative pictures as artifacts, links, bookmarks, title, language, metadata and the setting to show the title. After our fixes, a small report passes every machine-checkable veraPDF PDF/UA-1 rule. 1.6 s a file (median). |
| | Word itself (or docx2pdf, which drives Word) | Best layout, but Windows or Mac with Office; Microsoft doesn't support Office automation on a server. |
| | Gotenberg | An HTTP service around LibreOffice: the same output, one more service to run. |
| | pandoc to LaTeX to PDF | Loses the Word layout entirely; not a copy of the client's document. |
| | OnlyOffice Document Builder (AGPL) | Not tested: AGPL, and we found no tagged-PDF option to compare. |

**Decision.**

- **Intake.** A .docx is taken by its bytes, never its name: a ZIP whose content types name a Word document.
  The ZIP is read with limits (entries, sizes, total, compression ratio). Files with macros (a VBA part or a
  macro-enabled content type), DTDs or entities, password-protected Office files, old .doc files, Strict Open
  XML files and OpenDocument files named .docx are refused with plain words telling the client what to do.
  Nothing in the file is ever run, and the worker has no internet (ADR 17), so linked pictures can't be
  fetched.
- **Checks** (`engine/src/a11y_engine/word/check.py`), in the order of Microsoft's checker. Errors: a picture,
  chart, SmartArt or shape without alt text; a table (2 rows and 2 columns or more) without a header row; no
  title; no language; a form control without a title. Warnings: merged or split cells, nested tables, blank
  table rows, objects not in line with text and text boxes (reading order), link text such as "click here" or a
  long bare address, text colours under WCAG's 4.5:1 (3:1 for large text), tracked changes left in. Tips: no
  headings, skipped heading levels, text that looks like a heading but isn't one, long headings, blank lines for
  spacing, lists typed by hand, alt text that looks like a file name or Word's automatic caption.
- **Fixes, with the look unchanged** (`word/fix.py`):
  - headings typed as bold or bigger text get an outline level on the paragraph (their style and look stay),
    with levels from the type size and the headings around them; bold labels on forms and letters are left;
  - skipped heading levels are closed, keeping the outline (1, 3, 3, 1 becomes 1, 2, 2, 1);
  - a table's first row becomes its header row when it is set apart (bold, shaded, or the table style formats a
    first row; sure) or holds short labels (applied, sent to review); a first row of numbers is left;
  - the title comes from the Title paragraph, else the first top heading, else the file name (review);
  - the language is guessed from the text when none is set (review unless the guess is sure);
  - a form control's tag that reads as words becomes its title (review);
  - pictures get a drafted description, or the decorative mark, from the same Claude step and caps as PDFs
    (ADR 14), when a key is set. Every draft goes to review. Pictures Pillow can't read here (EMF, WMF, SVG) are
    left for the reviewer.
  Colours, link words, floating objects, tracked changes and typed lists are the author's to change: they go
  to the reviewer and into the client's report, never changed by the engine.
- **The PDF.** LibreOffice turns the fixed .docx into a tagged PDF in its own profile folder in the job's
  folder, in the job's sandbox and process group, and is killed after `A11Y_WORD_TIMEOUT_S` (240 s). That PDF
  then goes through every PDF stage like any other file (it is already tagged, so the repair route): veraPDF
  before and after, form field names, fonts, the proof that no page changed, and the review console. Claude is
  not called a second time on the PDF: descriptions belong in the Word file, so both files say the same.
- **Review.** The console shows a Word step first: what the checks found and fixed, the title and language,
  each picture (with its image when it is a PNG, JPEG or GIF) and each table. Edits go into the fixed .docx,
  and the PDF is made again from it, so the two never differ. Approval waits until every Word finding is fixed
  or checked by the reviewer, as for PDF items. The PDF made from the client's file replaces the client's
  original as the start for the console's PDF steps, and is deleted with the original once the review is done.
- **Delivery.** The client downloads the fixed Word file and the tagged PDF; the batch ZIP holds both. The
  report adds "Your Word file": Word checks before and after, what was fixed in it, and what is left for the
  author to change in Word. It says the PDF was made with LibreOffice and that fonts and page breaks can differ a
  little from Word.

**Measured** (2026-12-21, LibreOffice 24.2, veraPDF 1.30.4 PDF/UA-1, no Claude; `eval/scripts/word_eval.py`,
results in `eval/results/word.json`).

- **Answer key made here (120 files, seeded):** every check found every problem it was meant to and nothing
  else (precision and recall 1.0 for alt text, header rows, title, language, link text, contrast, typed
  headings and skipped levels), with look-alikes in the set (bold form labels, a one-row layout table, a first
  row of numbers, decorative pictures). Fixes right in every file: 100 tables (0 header rows put on numbers),
  55 titles, 53 languages (English and Spanish), 56 sets of typed headings at the right levels, 0 form labels
  made headings. The set is ours, so it shows the rules do what they say; the public files below show how they
  fare on other people's documents.
- **Public Word files (2,178):** LibreOffice's Writer test files, which are mostly files from real bug reports
  (1,759, MPL-2.0), and the Open XML SDK's test documents (419, MIT), pinned by commit in
  `eval/word/manifest.json`.
  - 2,094 opened, checked and fixed; 84 refused with a clear message (67 Strict Open XML, 7 macros, 6 passwords,
    2 OpenDocument files named .docx, 2 damaged); **0 crashes**. Every word kept in all 2,093 files that could be
    compared (1 has styles the comparison could not read). Checking and fixing take 0.01 s a file (median; the
    longest 1.2 s).
  - Files with at least one error-level finding: **1,917 → 626**. What is left is what needs a person or
    Claude: pictures without a description (365 files), tables whose first row doesn't read as a header (129),
    text too short to guess its language (113), form controls without a name (58).
  - **Tagged PDFs (a fixed sample of 195 files, every one picked by a hash of its name):** 192 made (2 took
    LibreOffice past 3 minutes, 1 it could not open). Passing every machine-checkable veraPDF rule: **15 of 192
    (7.8%) when the Word file is exported as it came, 135 of 192 (70.3%) after the fixes.** 47 of the rest fail
    only or mainly because a picture has no description, which the Claude step or the reviewer writes.
  - **Pages:** 189 of 192 PDFs look exactly the same with and without the fixes. In the other 3, a table that
    runs onto the next page now repeats its header row there, as Word does, which moves the lines after it.
- **Whole pipeline:** a one-page report with a picture, a table and typed headings takes about 11 s, about
  1.5 s of it LibreOffice.

**Consequences.**

- The PDF is LibreOffice's drawing of the Word file. Fonts are matched with the free same-width fonts in the
  image (Calibri, Cambria, Arial, Times, Courier), but a font the server doesn't have, or Word's own layout
  choices, can move a line or a page break. The report says so, and the reviewer sees every page.
- The engine image adds LibreOffice Writer without its GUI libraries; CI installs it and runs the Word tests,
  and the image check converts a Word file offline with a read-only root. The image takes the LibreOffice
  version its Debian release ships; the numbers above are from 24.2.
- Not done yet: .doc, .odt and Strict files (the client is asked to save as .docx), Excel and PowerPoint, alt
  text for EMF and WMF pictures, pictures in headers and footers (not checked), and changes the author has to
  make (colours, link words, floating objects, tracked changes, typed lists).
