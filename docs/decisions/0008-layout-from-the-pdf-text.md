# 8. Layout comes from the PDF's own text, not from a picture model (born-digital files)

Date: 2026-12-20 · Status: accepted (changes the blueprint's pick for phase 2)

**Context.** The blueprint picked PaddleOCR PP-DocLayoutV3 to find regions and reading order. For the
phase 2 scope (born-digital text PDFs: reports, agendas, minutes, policies) the file already states where every
character is, in which font and size. A picture model would re-guess that from pixels, add about 1 GB of
dependencies and seconds per page on CPU, and its regions would still have to be matched back to the
operators that draw them.

**Decision.** `structure/content.py` reads each page twice: pikepdf for the exact operator list the writer
copies, pdfminer.six (MIT) for character positions, fonts and Unicode. Both count the same content operators
(text, paint, XObject, inline image) in the same order, so character *n* is tied to operator *k* exactly. A page
where the counts differ is reported as unsupported instead of guessed. `structure/layout.py` builds lines and
paragraphs from the characters, finds headings by size and weight against the body size, lists by bullets or
numbers, figures from images, running headers and footers by repetition in the page margins, and the reading
order with an XY-cut that prefers cuts beside wide blocks, then column gaps.

**Disagreement routing.** Two independent signals give each page's order: the XY-cut and the order the file
draws its text in. Their Kendall tau goes into the plan; pages under 0.8 are flagged for careful review, and
under 0.9 the Claude reading-order check runs (when a key is set). That is the blueprint's "three signals"
design with the file's own order standing in for the layout model's.

Charts drawn with lines (common in Word and Excel exports and in papers) are found as dense groups of drawn
paths with little text inside; the group and its nearby small labels become one figure. A group with a lot of
text inside is more likely a table and stays text, flagged for the reviewer.

Shapes that sit behind reading text are not chart material. A shaded row, a table band or a coloured box behind
a paragraph is background: on the December 2026 agenda, 34 shaded rows behind the text were once taken for a
chart, and the whole body was tagged as one picture that a screen reader would skip. Now a path that lies under
a text block is left out of chart candidates. If reading text (anything longer than a short label) still
falls inside a candidate, it stays tagged as text: when it covers more than about a third of the area the
candidate is dropped, otherwise only the drawing and its labels become the figure. Every figure that covers
more than 40% of a page or holds more than 40 letters is flagged for the reviewer, and the review screen can
turn a drawn figure back into text. The browser checker has the matching check, so a file with its body text
inside a picture can no longer score 100.

**Consequences.** No GPU and no model download; a page takes milliseconds. Scanned pages, complex tables and
forms are out of scope and are reported as such. PP-DocLayoutV3 stays the candidate for phase 3 (scans and
tables), behind the same plan format.
