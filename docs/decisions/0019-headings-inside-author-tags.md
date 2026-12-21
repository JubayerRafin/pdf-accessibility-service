# 19. Headings inside the author's tags

Date: 2026-12-21 · Status: accepted

**Context.** The pilot review (`docs/pilot-review.md`, gap 2) found that city agendas and staff reports tagged by
Acrobat or Word come with every line as a paragraph: "1. CALL TO ORDER", "5.1 Approval of the Minutes",
"EXECUTIVE SUMMARY:" are bold, underlined, in capitals or bigger type on the page, and plain `P` (or list item
bodies) in the tags. A screen reader user can't jump from item to item, which is how people read an agenda. The
repair (ADR 10) keeps the author's tags by design, so it kept the problem. Of 27 tagged Dublin city documents up to
60 pages, 12 had no headings at all and 3 had one or two, some of them whole body paragraphs tagged as headings
(most of the rest are slide decks, whose slide titles PowerPoint tags as headings).

Two things made these files different from the untagged ones the layout step already reads:

- **Bold without a bold font.** Word draws bold Aptos (and other fonts that have no bold face installed) by
  filling *and stroking* the letters (text render mode 2, inside `q`/`Q`). The font is the regular one, so a
  font-name test sees no bold at all on these agendas.
- **Underlines** are separate thin rectangles under the text, often marked as artifacts, and staff reports use
  them (and italics) for their second and third levels.

**Options.**
1. *Rebuild the tags* of such files with the layout step: it finds headings, but it throws away the author's
   lists, tables, links and descriptions, which is what ADR 10 rejected.
2. *Leave them and flag the file*: no gain for the client; the reviewer can't add headings in the console.
3. *Retype the author's own paragraphs* that look like headings, in place, and send the unsure ones to the
   reviewer.

**Decision.** Option 3, in `structure/tag_headings.py` (deciding) and `structure/retag.py` (`_add_headings`,
changing the tree), run in the repair after figures and before heading levels are closed up:

- **What is read.** Every author `P`, and every list item body that holds its text directly, with its letters'
  size, bold (font name, or fill-and-stroke render mode, now tracked per operator with `q`/`Q` in
  `content.read_ops`), underline (a thin path just under the letters) and italics, its lines and position.
- **Sure headings:** type 15% bigger than the body text; or body-size bold or underlined lines that are also in
  capitals or numbered ("5.", "5.1", "II."), including a bold number and title followed by plain "- None". A
  capital label ending in a colon ("STAFF RECOMMENDATION:", "EXECUTIVE SUMMARY:") counts, unless it is one of a
  run of labels ("NOES:", "ABSENT:", "ATTEST:" in a signature block).
- **Unsure headings**, applied and listed for the reviewer to keep or turn back: bold, underlined or italic lines
  in mixed case with no number, only when the next paragraph is in another style and is either longer text or a
  less marked-out heading ("Background" over italic "Land Transfer ..."); a run of bold lines (a date and an
  address) is not a run of headings.
- **Never:** inside tables, list labels, figures, notes, captions, forms or contents; captions ("Figure 1.");
  sentences; text repeated in the top or bottom band of three pages; lines starting with a dash; a style that
  holds more than 40% of the letters (a document set in bold).
- **Levels.** With no author headings (or one or two), styles are ranked: bigger type, then unnumbered capitals
  ("REGULAR MEETING 7:00 PM"), then numbers by depth ("6." before "6.1"), then capital labels, then mixed case
  (bold and underlined, bold, underlined, italic). Stacked title lines share one level. With three or more author
  headings, only paragraphs in a style the author already used for a heading are added, at the author's level for
  it, plus a title in bigger type above their first heading: their outline is the best guide. A tree using the
  generic `H` gets nothing (PDF/UA does not allow `H` and `H1`-`H6` together).
- **How the tree changes.** A `P` becomes `Hn`: same object, same kids, attributes, descriptions and actual text.
  A list item body gets a new `Hn` inside it that takes over its content (parent tree updated), so the author's
  list stays a list. Nothing on the page changes; the validate stage proves it.
- **Review.** Each added heading is a `new_heading` item; sure ones arrive checked. In the console the reviewer
  can turn any of them back into the author's paragraph ("Not a heading") or keep it; the choice is stored in
  `kept_as_text` and the repair runs again from the original.

**Measured** (`eval/scripts/heading_eval.py`, key `eval/headings/key.json` written by hand from the rendered
pages; the "test" files were keyed before the engine ran on them): see `eval/results/headings.json` and the
README. Whether the engine keeps every author tag, table and description on the 370 tagged benchmark and
wide-set files is checked by `retag_eval.py` as before.

**Consequences.**
- Agendas and staff reports tagged by Acrobat come back with an outline a screen reader can jump through, with no
  manual tagging, and with every author tag kept.
- The rules are tuned on one city's documents (Word templates of one clerk's office); other templates will
  differ. The unsure tier and the reviewer's per-heading choice are the safety net, and the key can grow.
- Text the author left out of the tree, which the repair tags as new paragraphs, is not considered (one missed
  heading in the key). Body paragraphs that the *author* tagged as headings are left alone; they are a separate
  gap.
- `STAFF RECOMMENDATION:` under every agenda item becomes a small heading. Readers who navigate by heading hear
  it often; it is optional in the key and the reviewer can turn it back.
