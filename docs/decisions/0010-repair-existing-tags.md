# 10. Files that already have tags: repair in place, rebuild only when there is too little to keep

Date: 2026-12-20 · Status: accepted

**Context.** 257 of the 352 benchmark files and 61 of the wide test set's public documents already have tags,
and the engine used to skip them (settings fixes only). Client files look the same: Word, InDesign and LaTeX
export tags, but rarely all of them. A survey of the 257 benchmark files (`eval/scripts/retag_eval.py` keeps the
numbers; the survey script read each tree and ran veraPDF) found:

| What | Files |
|---|---:|
| The tree holds 99% or more of the visible text | 196 |
| 90 to 99% | 50 |
| Under 90% (under 50%: 5) | 8 |
| Have tables in the tree | 26 |
| Figures without a description | 97 |
| Custom types with no standard meaning (7.1-5) | 87 |
| Some content outside the tree and outside artifacts (7.1-3) | 195 |
| Links not in the tree (7.18.5-1) or without a description (7.18.1-2, 7.18.5-2) | 61 / 111 |
| Heading levels that skip (7.4.2-1) | 47 |
| Notes without an ID (7.9-1), layer configurations without a name (7.10-1) | 14 / 15 |

So the author's tree is usually right about most of the document and wrong at the edges.

**Options.**
1. *Strip and rebuild* (what Acrobat's "Autotag" does): one code path, but it throws away the author's table
   structure, list structure and alt text, which our engine cannot recreate (tables are phase 3, alt text needs a
   person or Claude). For 196 files that would trade a 99% tree for a guess.
2. *Repair in place* (what CommonLook and axesPDF expect a remediator to do by hand): keep every element and fix
   what is missing. More code, but nothing the author made is lost.
3. *Per file*: repair by default, rebuild only when the tree has too little to keep.

**Decision.** Option 3, in `structure/retag.py`:
- **Assess** each file. Rebuild when the tree is missing (MCID marks with no tree), empty, loops back on itself,
  or holds under 50% of the visible text, *and* the file has no tables or form fields. Form fields means an
  AcroForm that lists fields, or widget annotations: InDesign often writes an empty AcroForm, which is not a form.
  A file with marks, no tree and real form fields is repaired: the tree is built from the marks, each element
  taking its mark's own tag (a heading mark stays a heading, a picture mark a figure, inline marks become
  paragraphs), and the fields are left as they are, as a review item. Otherwise repair. A file
  that would be rebuilt but has tables is repaired and says why. A rebuild that the layout step cannot read
  falls back to repair.
- **Rebuild** removes the MCIDs (keeping ActualText, Lang and other properties on the marks), the tree and the
  parent keys, then runs the normal engine. The author's figure descriptions are carried over to the new figure
  that covers the same area (overlap of 50% or more).
- **Repair** keeps every element and adds only:
  - content outside the tree: drawings and small pictures become artifacts; short text in the top or bottom 7%
    of the page becomes a header, footer or page number artifact; other text becomes a paragraph placed right
    after the element that owns the nearest tagged content before it (never inside a table or list: after it);
    a picture bigger than 3% of the page becomes a figure with a placeholder description;
  - marked content whose element is missing is attached again (to the parent-tree element when that is known,
    otherwise to a new paragraph);
  - links and other annotations join the tree (inside the paragraph that holds their text, or as the OBJR of an
    existing Link element) and get a description from their visible text or address;
  - custom types get a role-map entry, from their name where it is clear (Footnote is Note, HyphenSpan is
    Span) and otherwise from what they contain; standard types that were remapped are restored;
  - figures and formulas without a description get the same placeholder as untagged files, which blocks
    approval until a person writes one;
  - heading levels are closed up (first heading H1, no level skipped), notes get an ID, layer configurations a
    name.
- **Uncertain changes go to the reviewer**: every new paragraph, guessed role, changed heading level, new figure
  and large untagged drawing is a review item (`repair.json`). Approval is blocked until each is checked and
  each figure has a description.
- **Same proof as untagged files**: only marked-content operators are added; drawing operators, pixels and text
  are compared page by page, and veraPDF must not find a new failure.

**Not done here.** Tables (fixing headers and scope) stay for phase 3; the repair keeps table elements exactly
as they are. Headings that InDesign styles map to P are kept as P (and flagged when the guess was ours): turning
them into headings needs the layout engine and a person. Fonts that are not embedded stay as they are.

**Consequences.** Already-tagged files now leave the engine with their structure kept and their machine-checkable
gaps closed; what the engine could not decide is in front of the reviewer, not hidden.
