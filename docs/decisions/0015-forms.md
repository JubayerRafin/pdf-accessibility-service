# 15. Fillable forms: names from the visible labels, one Form tag per widget, the form itself untouched

Date: 2026-12-20 · Status: accepted

**Context.** Until now a file with fillable fields was never tagged: the engine fixed settings only and left the
fields "for a person". A screen reader then reaches each box and says "edit text" or the field's internal name
("f1_01[0]", "Check Box 3"), and the tab key moves through boxes in whatever order the file stores them.

veraPDF 1.30.4 (PDF/UA-1) on 228 public forms shows how they fail. 162 forms from many makers (pdf.js and pdf-lib
test files, US federal forms), nearly all untagged:

| Rule | What it asks | Forms failing |
|---|---|---:|
| 7.18.3-1 | pages with annotations set the tab order to follow the structure (Tabs /S) | 156 |
| 7.18.4-1 | every widget sits in a Form element | 152 |
| 7.18.1-3 | every field has a name (TU, or Alt on its Form element) | 148 |
| 7.18.4-2 | a Form element without a Role holds one widget and nothing else | 18 |

Of their 2,169 fields, 1,284 have no name at all and 25 have one that is only an internal code. Of 80 radio
groups, 72 call their choices "Choice1", "Choice2". 66 tagged US Veterans Affairs forms made with LiveCycle fail
differently: the tab order (44), comment annotations outside the tree (22), widgets outside Form elements (11),
Form elements holding several widgets or placeholder objects (6), and 40 of them also carry an XFA form.

**Decision.**
- **Forms no longer stop tagging.** Untagged files with fields are tagged like any other, and a file with
  fields whose tags hold too little text may be rebuilt. The new forms step runs inside the settings stage,
  after font text maps are added (`a11y_engine/forms/`), so it reads labels as text on files whose fonts had no
  Unicode map, and before fonts are embedded, so undoing an embedding keeps the names and tags.
- **Each field gets a name from what a sighted person reads next to it** (`forms/labels.py`): the text inside the
  box, then to its left, above it, to its right (check boxes and radio buttons) and, last, below it. Text is
  grouped into phrases (leader dots, underscores and box glyphs end a phrase), a phrase belongs to the nearest
  field that can claim it, and a label runs on to the next line when the lines belong together. Headers over
  columns of boxes ("A. Name", row 2), a header spanning several columns, the question of a radio group or a
  group of check boxes ("Marital status") and each box's own choice ("Married") are found the same way. Radio
  groups get the question as their name and each choice as Alt on its Form element ("Marital status:
  Married"). When several fields would get the same name, the text to their right or "(2 of 3)" tells them
  apart.
- **The author's own name wins when it means something.** A TU that is not a default or code ("Text1",
  "f1_01[0]", "Check Box 3", the field name itself when that is a code) is kept; it is the author's words and
  often longer than the label.
- **Required.** When a page explains that an asterisk means required, or the label says "required", the name
  gets " (required)". The field's own Required flag is never set: it changes how a form submits, and the form
  must work exactly as before.
- **One Form element per widget, read right after its label** (`forms/tags.py`): a new Form element holds an
  object reference to the widget and goes into the tree just after the element that holds the label's last
  character, or near the box when no label was found. Each widget gets its own StructParent entry in the
  parent tree. Existing Form elements are kept and fixed: split so each holds one widget, references to
  placeholder objects removed, empty ones removed, and ones holding only text turned back into text. Every page
  with annotations reads in structure order (Tabs /S).
- **Nothing else changes.** Values, flags, actions, appearance streams, the widgets' places and the page
  drawing stay byte-identical; only TU, StructParent and the tree are written. The evaluation fills every field
  with pypdf before and after and compares the results.
- **A person checks what is unsure.** A field goes to the reviewer when its label was far, two labels were
  about as close, the label is long or looks cut from a longer line, several fields share it, the name came from
  the internal field name, or nothing was found (the name is then "Field name needed" and approval is blocked).
  The review console has a Form fields step: the reviewer can rename any field, mark it required, confirm a
  name, or confirm all. Edits are kept when the file is written again from the original.
- **XFA forms** keep their XFA; Acrobat may show the XFA form instead of the tagged one, so the reviewer is told
  to check every name before approving.

**Results** (`eval/results/forms.json`, full evaluation in CI; method in `eval/forms/README.md`). 46 public
forms, CPU only, no Claude:
- Files with no PDF/UA form rule failing: 6 before, 39 after (37 in the first version; SF-52 and one
  stripped federal form now pass). What still fails: 4 pdf.js test files the engine can't tag (no text),
  where fields get names but no Form elements, and comment annotations (sticky notes, ink) on 2 files, which
  are not form fields. One pdf.js test file (a prefilled 1040) gives no output, as in the first version.
- Names on 265 hand-checked fields from 15 forms: 169 right and sent out without review, 52 right and sent to
  a person, 33 wrong and sent to a person, **0 wrong without review**, and all 11 fields with no visible
  label sent to a person.
- Pages that changed: 0. Field dictionaries changed (other than the name and the tree link): 0. Fill results
  that differ: 0. No veraPDF rule newly failing on any file that comes out.

**Update 2026-12-21: no wrong name without review.** The first version sent 4 wrong names and 2 names for
fields with no label out unchecked. Each had its own cause, and each is now fixed or sent to a person:

| Field | Was named | Cause | Now |
|---|---|---|---|
| SF-1152 Location | "Location (City,stateandZIPcode)" | the font's glyph boxes overlap, so every gap was negative and the space glyphs were dropped | space glyphs are word breaks, and gaps are measured against each font's usual letter spacing: right |
| SF 144 mask1, Clear | "STANDARD FORM 144 (Rev. 10/95)", "Previous Edition Usable" | the form's number and edition read as labels | form numbers, editions, stock and page numbers are never labels: no label, to a person |
| SF 144 "Yes" (item 8) | "...: Yes - Spouse of a disabled veteran" | "Yes —" was cut from the rest of its line, then took the next choice's line | a choice ending on a dash reads on along its line; a line starting at another box is that box's choice: right |
| SF 2808 Claim Number | "CSA" | a short code beside the box, not the question above it | the question and the code together, to a person |
| SF 2808 Share 4 | "Shares desig" | a note under the box, cut at a hyphen | a label cut by a hyphen goes to a person |

New reasons a name goes to a person (shown in plain words in the review console): a label cut by a hyphen or
a slash, or the last line of a label that wraps; several numbered labels or a legend of codes read together
("13. Pay Basis 16. Pay", "1 - Permanent 3 - Indefinite"); a PART or Section heading; text under a field on a
page whose labels sit above or beside their fields (signature and date lines excepted); and a page whose text
does not read as words of any language. A group's question is also never text printed over another field's
box. Across all 2,614 fields of the 46 forms, 11 more names go to a person than before (531 against 520).

**SF-52** failed the final check because its four fonts name every glyph by number ("G36", the TrueType glyph
index, as the Windows PostScript driver writes them) with no text map: its text read as letters shifted by a
constant ("6WDQGDUG" for "Standard"). The document's language could not be found, so the placeholder
descriptions of its pictures had no language (rule 7.2-22), and every label read from its pages was gibberish
("&RGH"). The font step now maps such glyphs through the TrueType standard glyph order and keeps the maps only
when the text then reads as words (`pdf/fonts.py`); the settings stage adds text maps before it reads the
title and language. SF-52 now reads "Standard Form 52 ...", gets English, passes the final check, and 79
items wait for the reviewer, most of them its 112 field names (a spot check of the names sent out unchecked
against the page found them right). A form whose text still doesn't read as words gets no names from its
pages: they come from the internal field names, and each goes to a person.

**Not done.** SF-52 is not in the hand-checked key. Files the engine can't tag (scans, pages with no text) get names but no Form elements. Comment
annotations are not tagged. Required is only read from the page; a field marked required by script is not.
Labels drawn as pictures are not read. The Required flag, field order in the AcroForm and the XFA form are
never changed.
