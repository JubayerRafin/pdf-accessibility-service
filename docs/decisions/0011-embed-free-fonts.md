# 11. Fonts that are not embedded: embed a free font with the same widths, prove the page looks the same

Date: 2026-12-20 · Status: accepted

**Context.** After the repair of existing tags ([ADR 10](0010-repair-existing-tags.md)), the most common rule
still failing was veraPDF 7.21.4.1-1, "every font used must be embedded": 213 of the 370 already-tagged files,
and 151 of them failed nothing else (apart from the PDF/UA identifier, which is only added when nothing else
fails). The engine left these fonts alone, because a substitute font could change how the page looks.

A survey of the 370 files (618 font objects in 224 files that draw with a font they don't carry):

| Font family | Font objects |
|---|---:|
| Times-Roman, Times-Bold, Times-Italic, Times-BoldItalic | 190 |
| Times New Roman (all styles) | 192 |
| Helvetica (all styles) | 139 |
| Arial (all styles) | 62 |
| ZapfDingbats | 25 |
| Georgia | 9 |
| Courier New | 1 |

By kind: 268 TrueType fonts with WinAnsi encoding and their own width table (Word's output), 255 standard Type 1
fonts with no width table (the 14 standard fonts, whose widths are defined by Adobe's metrics), and 94 Type 1
fonts with a custom encoding. No composite (CID) font was missing its program in this set.

**Options.**
1. *Leave them* (as before): no page changes, but these files can never pass.
2. *Embed the real fonts* (Arial, Times New Roman): their licenses don't allow us to distribute them.
3. *Convert text to outlines*: the text would no longer be text. Out of the question for accessibility.
4. *Embed free fonts drawn to the same widths.* Liberation Sans, Serif and Mono were made to match Arial,
   Times New Roman and Courier New letter for letter (and Arial matches Helvetica, Times New Roman matches
   Times); Carlito matches Calibri; Caladea matches Cambria. All are under the SIL Open Font License 1.1, which
   allows embedding in documents and commercial use (documents that embed them are not covered by the license),
   and their embedding flag (OS/2 fsType) is 0, "installable". URW's base-35 fonts would also cover Symbol and
   ZapfDingbats, but they are AGPL with a font exception; not needed for a first step. Georgia has no
   same-width free font that we checked.

**Decision.** Option 4, in `engine/src/a11y_engine/pdf/embed_fonts.py`, run in the settings stage after the
font text maps:
- **Which fonts:** simple fonts (one byte per letter) whose name is one of the families above (by name only:
  "Arial Narrow", "Arial Black", "Helvetica Neue" or "Times Semibold" have other widths and are left). Composite
  fonts address letters by glyph number in a font we don't have, so they are left.
- **Width gate:** for every letter the file actually draws with the font (content streams, forms with the
  caller's font, annotation appearances, fonts restored by `Q`), the free font must have the letter, and its
  width must equal the width the file states within 1/1000 of the font size (veraPDF's own tolerance for rule
  7.21.5-1). For the standard 14 fonts, the stated width is Adobe's (`pdfminer`'s copy of the core metrics).
  Measured: Liberation matches Helvetica and Times for every ASCII letter; five Latin-1 signs differ (¯ ± · µ ÷),
  and a font that draws one of them is left. Courier matches exactly.
- **What changes in the file:** only the font dictionary. The font program is added as a TrueType subset of
  the letters used (`fontTools`, subset tag in the name), the subtype becomes TrueType, the encoding becomes
  WinAnsi plus the differences the used codes need with Adobe Glyph List names (rules 7.21.6), the file's widths
  are kept (and written out for standard fonts, from the same Adobe metrics viewers already use), the file's
  own font metrics in the descriptor are kept. Content streams are not touched, so no letter moves.
- **Letter check** (`structure/verify.py`, `letter_check`): every page that draws with an embedded font is
  rendered with PDFium before and after at 216 dpi. Each letter drawn with a new font (up to five of each letter
  per font and page) is cut out of both renders and compared at its own size: ink (total darkness) and shape
  (dark pixels with no dark pixel near them in the other render, within 8% and 4% of the letter's height), and
  whether it now leans (italic for upright). Outside the letters, the page must not change at all. A font on a
  page fails when one letter loses or gains half its ink, one letter's cut-outs are more than half unexplained,
  or, over 5 or more letters, the median ink changes by more than about 16%, the mean tight-radius shape
  difference is over 6%, or more than 6% of letters lean. A font that fails anywhere is put back as it was and
  the file is embedded again without it.
- **Validation as before:** drawing operators identical, text identical, and veraPDF must find no newly
  failing rule; otherwise the embedded fonts are all taken out again and the file goes out as before. The
  integrity report now lists pages whose letter outlines changed separately from pages that look different
  (which must stay 0).
- **Reviewer:** fonts left or put back are listed in the review console with the reason ("Export the source
  file again with fonts embedded"). They don't block approval: a person can't fix them in the console.

**Calibration of the letter check** (`eval/scripts/letter_check_eval.py`, results in
`eval/results/letter-check.json`), on the 214 files with a font to embed: the engine's own swaps, and five
deliberately wrong swaps (width gate off) that the check must catch. Share of font groups (a font on a page,
5 or more letters) flagged:

| Swap | Groups | Flagged |
|---|---:|---:|
| The engine's own (Liberation for Arial, Helvetica, Times, Times New Roman) | 748 | 34 (4.5%), put back |
| Bold for regular and back | 757 | 99.9% |
| Serif for sans and back | 758 | 99.7% |
| Letters "e" and "a" missing | 669 | 99.7% |
| Italic for upright and back | 757 | 73.8% |
| "e" drawn as "c", "a" as "o" (look-alikes) | 104 | 3.8% |

- The engine's own swaps that were flagged are real differences, so putting them back is right: Liberation's
  bullet (•) is about 13% smaller than Arial's (4 government documents), Liberation Mono is visibly heavier than
  Courier New (1 file), and three small differences (a period and two letter shapes) in two files.
- Not caught well: italic for upright where the letters barely lean at small sizes, and a look-alike letter.
  Neither can come from the engine as built: the style comes from the font's name, and Helvetica and Arial in
  their regular and oblique styles share widths, but Times does not; a letter drawn as another letter would also
  change the extracted text, which the validation requires to be identical.
- Before the letter check existed in this form, the first page comparison caught a real bug: a font restored by
  `Q` (end of a graphics state) was missed, so the subset lacked a letter and "Psychology" lost its "P". The
  usage scan now follows `q`/`Q`, `gs` font settings and forms that inherit the caller's font, with a test.
- **What "the same" means here:** a font that is not embedded looks different in every viewer: Acrobat draws its
  own substitute, Chrome (PDFium) its built-in fonts, others what the system has. The check compares with
  PDFium's look. After embedding, every viewer draws the same outlines at the same positions.
- **Speed:** a median of 0.4 s per file for embedding and the letter check (90th percentile 1.8 s, longest
  18.7 s for a 60-page file), on one CPU core.

**Consequences.** Files whose only problem was a missing standard font can now pass veraPDF's font rules;
files with rare fonts, symbol fonts or a letter whose width differs still fail 7.21.4.1-1, and the reviewer is
told why. The free fonts come from the operating system (`fonts-liberation`, `fonts-crosextra-carlito`,
`fonts-crosextra-caladea`, installed in the engine image and in CI; `A11Y_FONT_DIRS` points elsewhere), and
`A11Y_EMBED_FONTS=false` turns the step off. The measured effect on veraPDF results is in the README.
