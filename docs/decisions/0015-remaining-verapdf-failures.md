# 15. The veraPDF failures left after the engine: fix each cause that is safe, explain the rest

Date: 2026-12-20 · Status: accepted

**Context.** After font embedding ([ADR 11](0011-embed-free-fonts.md)), 76 of the 370 already-tagged files and
15 of the untagged files the engine tags still failed at least one machine-checkable veraPDF PDF/UA-1 rule (the
PDF/UA identifier, rule 5-1, fails on all of them because it is only added when nothing else fails). Every
remaining failure was run again with veraPDF's details and grouped by rule and root cause:

| Cause | Rules | Files |
|---|---|---:|
| LaTeX papers whose text a later tool gave real spaces, drawn with subset fonts that have no space glyph | 7.21.4.1-2, 7.21.5-1 | 19 tagged |
| Fonts not embedded: Times-Roman drawing µ or ≤ (narrower than in Liberation Serif), Helvetica-Oblique, Georgia, Arial and Courier New whose letters looked different | 7.21.4.1-1 | 18 tagged, 1 untagged |
| Letters whose fonts name them with private codes (H11005, g1) or map them to U+0000 | 7.21.7-1, 7.21.7-2 | 6 tagged, 13 untagged |
| Author tables whose rows don't line up (a group label in one cell, a cell missing where the page shows nothing) | 7.2-42, 7.2-43 | 18 tagged |
| Content outside the tree: elements the tree no longer reaches, parent tree gaps, blank marked content nested in tagged text | 7.1-3 | 9 tagged |
| Decoration tagged as an Artifact structure element (PDF 2.0) while the page also marks it as an artifact | 7.1-1, 7.1-2 | 2 tagged |
| Figures or paragraphs straight in a table row; links or references straight in a list item | 7.2-10, 7.2-20 | 7 tagged |
| A link annotation the author put in a P | 7.18.5-1 | 1 tagged |
| Optional content (layer) configurations without a name, on files the engine rebuilt | 7.10-1 | 2 tagged |
| Too little readable text to tell the language | 7.2-33, 7.2-34, 7.2-24 | 3 tagged, 1 untagged |
| PDF 2.0 files (PDF/UA-1 is defined for PDF 1.x) | 6.1-1 | 2 tagged |

**Decision.** Fix a cause only where the page draws exactly the same pixels and none of the author's content,
tags or descriptions is lost; send everything else to the review console with the reason and what a person can
do. The proofs stay as they were: drawing operators identical, PDFium renders identical (or, for fonts the
engine embeds, every letter checked), text identical or better, no rule newly failing.

- **Missing glyphs** (`pdf/font_programs.py`). A viewer draws a missing glyph with .notdef. When .notdef has no
  outline, the page shows nothing there and only the font dictionary's width moves the pen. The engine adds a
  glyph with the missing name, no outline and the stated width to the Type 1 program (inserted into the
  decrypted glyph table, re-encrypted, lengths updated) or the CFF program (fontTools), and lists it in
  /CharSet. Every page is rendered before and after at 72 and 144 dpi; any difference puts the fonts back.
  Not done when .notdef draws a box (the box would disappear), for TrueType and composite fonts, and for
  programs fontTools can't read.
- **Second choices for standard fonts** (`pdf/embed_fonts.py`). URW's Nimbus Roman, Sans and Mono (Debian
  package `fonts-urw-base35`, AGPL with a font exception that allows embedding in documents) are drawn to
  Adobe's own Times, Helvetica and Courier widths, including µ, and their oblique is Helvetica's. They are
  tried when Liberation has a letter of another width, or after the letter check puts Liberation back. They are
  CFF fonts, embedded as a Type 1 font (FontFile3 /Type1C) whose encoding names the program's own glyphs.
  Liberation stays first, so no file the engine already embedded changes.
- **Georgia.** Gelasio (Eben Sorkin, SIL OFL) is drawn to Georgia's widths; every letter in the four Georgia
  files matched. It is not packaged by Debian, so static instances made from the google/fonts variable font
  ship with the engine (`engine/src/a11y_engine/fonts/gelasio`, with the license and how they were made). The
  letter check still compares each letter with PDFium's rendering of the original, and puts Gelasio back where
  the italic or a period looks different.
- **Table rows** (`structure/repair_rules.py`). veraPDF counts the columns each row fills, including cells
  that span down from rows above. A row with one cell (a group label, a heading across the table) gets a
  ColSpan over the whole table. A row with fewer cells gets empty data cells: the columns' centres come from
  rows whose cells fill every column, each cell goes to the nearest column in order, and the empty cells go
  where the page shows nothing. Empty cells are what the page shows; a RowSpan from the row above would be a
  guess about meaning. Without positions the row is left as it is and flagged.
- **Children** (`repair_rules.py`): a Figure or a P straight in a TR gets a TD around it; other children of an
  LI go into its LBody (a new one when it has none); a link OBJR in a P or Span gets a Link element. The
  parent tree follows the content that moves.
- **Decoration tagged twice**: an element of type Artifact whose content the page also marks as an artifact
  leaves the tree; the content stays an artifact on the page.
- **Content outside the tree**: the repair no longer gives lost content to an element the tree doesn't reach
  (the parent tree of some Word exports points at orphans); parent tree entries missing for content an element
  owns are filled in; a marked sequence without an MCID nested inside tagged text, when it draws no letters (a
  stray space), gets an MCID owned by the same element. A nested sequence with letters is left, because giving
  it its own MCID would move its words to the end of the element in reading order.
- **Layer names**: named in the settings stage on every route, not only in repairs.
- **Fonts of empty form fields** (`embed_fonts.py`). An empty text field's appearance selects a font and
  shows an empty string, often with the font written straight into the appearance's resources; veraPDF still
  asks for it to be embedded. Such fonts get an object of their own and the same-width free font with the plain
  letters a field could show (or the space alone). A font that is also the form's default font (/DR), which
  viewers use for what a person types, is copied first, so the default font and typing stay as they were. The
  appearance streams' bytes don't change, and the forms evaluation checks that every field fills in the same.
- **Explanations** (`pipeline/explain.py`): each rule that still fails gets one note in the review console:
  why the engine left it and what to do (for example, PDF 2.0 files: export as PDF 1.7 or check against
  PDF/UA-2; private glyph names: check what the symbols are and export with Unicode font maps).

**Not done, and why.**
- *Guessing letters for private glyph names* (Linotype's H-numbers, g1-g4, unnamed glyphs mapped to U+0000).
  Matching glyph shapes against a reference font would often be right, but a wrong letter read aloud is worse
  than a symbol the reviewer is told about. A shape matcher with a person confirming each symbol could come
  later in the review console.
- *Lowering PDF 2.0 files to 1.7*: features of 2.0 could be lost; the reviewer decides.
- *A language for files with almost no text*: the engine doesn't guess; the reviewer sets it.
- *Times-Roman drawing ≤ at Adobe's Symbol width (549)*: no free Times has that width for ≤.

**Consequences.** Measured by the full evaluation in CI on 2026-12-20: 347 of the 370 already-tagged files pass
every machine-checkable veraPDF rule (294 before), and 109 of the 123 untagged files the engine tags (107 before),
with no page that looks or draws differently and none of the author's structure or descriptions lost. The 23 + 14
files that still fail are the "not done" cases above, each explained in the review console. The engine image grows by the
URW fonts (about 10 MB) and Gelasio (430 KB). Passing veraPDF is still not a claim that a file is accessible:
reading order, descriptions and meaning are checked by a person.
