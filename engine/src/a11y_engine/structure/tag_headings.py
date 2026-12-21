"""Find the headings an author left as plain paragraphs inside an existing tag tree.

Acrobat and Word tag many council agendas, staff reports and notices with every line as a
paragraph: the agenda items, the meeting parts and the section titles look like headings on
the page (bigger type, bold, capitals, a number, an underline) but a screen reader user
can't jump between them. The repair keeps the author's tags, so this step only decides which
of the author's own paragraphs are headings and at what level (see
docs/decisions/0017-headings-inside-author-tags.md); retag.py then retypes them in place.

The rules, in order of how sure they are:

- *sure*: a short paragraph in type clearly bigger than the body text; or at body size, bold
  (by font, or drawn with a stroke as Word does for Aptos and other fonts without a bold
  face) or underlined, and also in capitals or numbered ("5.", "5.1", "II.");
- *unsure*, so the reviewer confirms each one: bold, underlined or italic in mixed case with
  no number, when the next paragraph is in another style; a centred line in capitals.

Never a heading: anything inside a table, list label, figure, note, caption, form or table of
contents; text that repeats at the top or bottom of several pages (a running header the
author tagged); a caption
("Figure 1. ..."); a sentence (ends with a full stop and has no number); a label that ends
with a colon unless it is short, bold and in capitals ("STAFF RECOMMENDATION:"), and even
then not in a run of labels ("NOES:", "ABSENT:", "ATTEST:"); a line that starts with a dash; an
e-mail or web address; an unnumbered line of more than 20 words, or one that comes back
three times or more (the words of a diagram on every slide);
a style that holds so much of the text that it is the body text.

Levels: when the author tagged no headings (or only one or two), styles are ranked: bigger
type first, then unnumbered capitals, then numbered lines by how many parts the number has
("5." before "5.1"), then capital labels ending in a colon, then unnumbered mixed case
(bold and underlined, bold, underlined, italic). Title lines stacked at the top of a page ("Regular
Meeting of the" over "DUBLIN PLANNING COMMISSION") share one level. When the author tagged
headings, only paragraphs in a style the author already used for a heading are added, at
the author's level for that style: their headings are the best guide to their outline. The
one exception is a title in bigger type than any of theirs, above their first heading.
"""

from __future__ import annotations

import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from itertools import pairwise

from a11y_engine.structure.content import Char
from a11y_engine.structure.layout import build_lines

# Where the author's paragraphs are something other than body text.
SKIP_INSIDE = frozenset(
    {
        "Table", "TR", "TH", "TD", "THead", "TBody", "TFoot", "TOC", "TOCI", "Figure",
        "Formula", "Note", "Caption", "Form", "Index", "BibEntry", "Lbl", "Reference",
        "Link", "Annot", "Ruby", "Warichu", "Private", "Artifact",
    }
)  # fmt: skip
BIG = 1.15  # type this much bigger than the body text is heading type
BODY_MIN = 0.95  # bold or underlined at body size: not smaller than this
BOLD_SHARE = 0.9  # share of the letters that must be bold (or underlined) for a bold line
COMMON_STYLE = 0.4  # a body-size style holding more of the letters than this is body text
LEAD_BOLD = 0.6  # "7. UNFINISHED BUSINESS - None": a bold start this long, plain after it
MAX_CHARS = 150
MAX_LINES = 2
MAX_LINES_BIG = 3
# a numbered agenda item's title runs longer ("5.4 Purchase and Sale Agreement with ...")
MAX_CHARS_NUMBERED = 250
MAX_LINES_NUMBERED = 3
LABEL_MAX = 40  # "STAFF RECOMMENDATION:" is a heading; a longer line ending in ":" is not
LABEL_RUN_GAP = 40  # labels with less text than this between them are a form, not sections
REPEATS = 3  # the same unnumbered line this many times: a label in a graphic, not a section
MAX_WORDS = 20  # unnumbered headings are short; a longer line in big type is a pull quote
REPEAT_PAGES = 3  # the same text on this many pages, in the top or bottom band: a running
MARGIN = 0.1  # header or footer the author tagged (the band is this share of the page)
TITLE_GAP = 1.6  # stacked title lines: gap between them at most this many line heights

# "5." "5)" "5.1" "5.1.2": a lone number needs its dot or bracket ("2 pm to 4 pm" is no item)
_NUMBER = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){1,3})\.?\s+\S|^(\d{1,2})[.)]\s+\S")
_ROMAN_OR_LETTER = re.compile(r"^(?:[IVX]{1,5}|[A-Z])[.)]\s+\S")
_CAPTION = re.compile(r"^(figure|fig\.|table|chart|exhibit|graph|map|photo)\s*[\dIVX]+", re.I)
_PAGE = re.compile(r"^(page\s*)?\d{1,4}(\s*(of|/)\s*\d{1,4})?$|^-\s*\d{1,4}\s*-$", re.I)
_DIGITS = re.compile(r"\d+")
# an address, not a title: e-mail, web address or a bare domain ("api.govinfo.gov")
_CONTACT = re.compile(
    r"@|https?://|www\.|^(e-?mail|tel|phone|fax)\b|^\S+\.(com|org|gov|edu|net|io|int)(/\S*)?$", re.I
)


@dataclass
class TextElem:
    """One of the author's text paragraphs, with how it looks on the page."""

    key: int  # the caller's handle for the element (its position in tree order)
    std: str  # "P", or "LBody" for a list item body that holds its text directly
    page: int
    chars: list[Char]
    page_width: float
    page_height: float
    bold_ops: set[int] = field(default_factory=set)  # operators drawn fill-and-stroke
    underlines: list[tuple[float, float, float, float]] = field(default_factory=list)
    inside: frozenset[str] = frozenset()  # standard types of its ancestors
    # filled in by measure()
    text: str = ""
    lines: int = 0
    size: float = 0.0
    bold: float = 0.0  # share of letters bold
    bold_lead: float = 0.0  # share of letters in the bold run the paragraph starts with
    underlined: float = 0.0  # share of letters underlined
    italic: float = 0.0  # share of letters italic
    x0: float = 0.0
    y0: float = 0.0
    x1: float = 0.0
    y1: float = 0.0

    def measure(self) -> TextElem:
        inked = [c for c in self.chars if c.text.strip()]
        lines = build_lines(self.chars)
        lines.sort(key=lambda ln: (-ln.y1, ln.x0))
        self.text = " ".join(" ".join(ln.text for ln in lines).split())
        self.lines = len({round(ln.y0) for ln in lines if not ln.rotated})
        if not inked:
            return self
        self.size = statistics.median(c.size for c in inked)
        letters = [c for c in inked if c.text.isalpha()] or inked
        flags = [c.bold or c.op in self.bold_ops for c in letters]
        self.bold = sum(flags) / len(letters)
        lead = next((i for i, f in enumerate(flags) if not f), len(flags))
        self.bold_lead = lead / len(letters) if not any(flags[lead:]) else 0.0
        self.underlined = sum(_underlined(c, self.underlines) for c in letters) / len(letters)
        self.italic = sum(c.italic for c in letters) / len(letters)
        self.x0 = min(c.x0 for c in inked)
        self.x1 = max(c.x1 for c in inked)
        self.y0 = min(c.y0 for c in inked)
        self.y1 = max(c.y1 for c in inked)
        return self


def _underlined(c: Char, rules: list[tuple[float, float, float, float]]) -> bool:
    mid = (c.x0 + c.x1) / 2
    size = max(c.size, 1.0)
    for x0, y0, x1, y1 in rules:
        if x0 - 1 <= mid <= x1 + 1 and c.y0 - 0.25 * size <= (y0 + y1) / 2 <= c.y0 + 0.35 * size:
            return True
    return False


def underline_rules(
    boxes: list[tuple[float, float, float, float]],
) -> list[tuple[float, float, float, float]]:
    """Thin horizontal paths: what an underline is drawn with."""
    return [b for b in boxes if b[3] - b[1] <= 1.6 and b[2] - b[0] >= 4]


@dataclass
class Found:
    key: int
    level: int
    sure: bool
    why: str
    text: str
    page: int


@dataclass
class _Cand:
    e: TextElem
    sure: bool
    why: str
    big: bool
    caps: bool
    depth: int  # number parts: "5." is 1, "5.1" is 2, none is 0
    label: bool  # ends with a colon
    em: int = 0  # 3 bold and underlined, 2 bold, 1 underlined, 0 italic or none
    size_key: float = 0.0


def body_size(elems: list[TextElem]) -> float:
    """The size most of the letters are set in."""
    sizes: Counter[float] = Counter()
    for e in elems:
        for c in e.chars:
            if c.text.strip():
                sizes[round(c.size * 2) / 2] += 1
    return sizes.most_common(1)[0][0] if sizes else 0.0


def _depth(text: str) -> int:
    m = _NUMBER.match(text)
    if m:
        return m.group(1).count(".") + 1 if m.group(1) else 1
    return 1 if _ROMAN_OR_LETTER.match(text) else 0


def _norm(text: str) -> str:
    return _DIGITS.sub("#", " ".join(text.lower().split()))


def _centred(e: TextElem) -> bool:
    w = e.page_width
    return w > 0 and e.x1 - e.x0 < 0.8 * w and abs((e.x0 + e.x1) / 2 - w / 2) < 0.04 * w


def _style(e: TextElem) -> tuple[float, bool, bool, bool]:
    return (
        round(e.size * 2) / 2,
        e.bold >= BOLD_SHARE or e.bold_lead >= LEAD_BOLD,
        e.underlined >= BOLD_SHARE,
        e.italic >= BOLD_SHARE,
    )


def _in_margin(e: TextElem) -> bool:
    h = e.page_height
    return h > 0 and (e.y0 >= h * (1 - MARGIN) or e.y1 <= h * MARGIN)


def classify(e: TextElem, body: float) -> _Cand | None:
    """Is this paragraph heading-like, and how sure is that? Ignores the rest of the file."""
    text = e.text
    if not text or e.inside & SKIP_INSIDE or body <= 0:
        return None
    depth = _depth(text)
    big = e.size >= body * BIG
    if depth:
        max_chars, max_lines = MAX_CHARS_NUMBERED, MAX_LINES_NUMBERED
    else:
        max_chars, max_lines = MAX_CHARS, MAX_LINES_BIG if big else MAX_LINES
    if len(text) > max_chars or e.lines > max_lines:
        return None
    compact = text.replace(" ", "")
    letters = [ch for ch in text if ch.isalpha()]
    if len(letters) < 2 or len(letters) < 0.5 * len(compact):
        return None
    if _CAPTION.match(text) or _PAGE.match(text) or text.endswith((",", ";")):
        return None
    if text[0] in "-–—•*_=":
        return None  # "- END -", a bullet or a rule drawn with characters
    if _CONTACT.search(text) or (not depth and len(text.split()) > MAX_WORDS):
        return None
    caps = len(letters) >= 4 and not any(ch.islower() for ch in letters)
    label = text.endswith(":")
    bold = e.bold >= BOLD_SHARE or (depth > 0 and e.bold_lead >= LEAD_BOLD)
    under = e.underlined >= BOLD_SHARE
    emph = e.size >= body * BODY_MIN and (bold or under)
    em = 2 * bold + under
    if text.endswith(".") and not depth and not (caps and emph):
        return None  # a sentence
    if label and not (emph and caps and len(text) <= LABEL_MAX):
        return None
    what = "bold" if bold else "underlined"
    if big:
        return _Cand(e, True, "bigger type", True, caps, depth, label, em)
    if emph and (caps or depth):
        how = "in capitals" if caps else "numbered"
        return _Cand(e, True, f"{what} and {how}", False, caps, depth, label, em)
    if emph:
        return _Cand(e, False, what, False, caps, depth, label, em)
    if e.size >= body * BODY_MIN and e.italic >= BOLD_SHARE and not label and not depth:
        return _Cand(e, False, "italic", False, caps, depth, label, 0)
    if caps and _centred(e) and e.size >= body * BODY_MIN and not label:
        return _Cand(e, False, "centred capitals", False, caps, depth, label, 0)
    return None


def find_headings(
    elems: list[TextElem], author: list[tuple[TextElem, int]] | None = None
) -> list[Found]:
    """The author's paragraphs that are headings, with a level each, in tree order.

    `author` holds the author's own headings (their look and level), if any.
    """
    author = author or []
    for e in elems:
        e.measure()
    for e, _ in author:
        e.measure()
    body = body_size(elems)
    if body <= 0:
        return []

    pages_of: dict[str, set[int]] = defaultdict(set)
    for e in elems:
        if e.text and _in_margin(e):
            pages_of[_norm(e.text)].add(e.page)
    styles: Counter[tuple[float, bool, bool, bool]] = Counter()
    for e in elems:
        styles[_style(e)] += sum(ch.isalpha() for ch in e.text)
    n_letters = sum(styles.values())

    found: list[tuple[int, _Cand]] = []
    for i, e in enumerate(elems):
        c = classify(e, body)
        if c is None or (_in_margin(e) and len(pages_of[_norm(e.text)]) >= REPEAT_PAGES):
            continue
        if not c.big and styles[_style(e)] > COMMON_STYLE * n_letters:
            continue  # the body text itself is set this way
        if not c.sure:
            nxt = next((x for x in elems[i + 1 :] if x.text), None)
            if nxt is None or _style(nxt) == _style(e):
                continue  # a run of bold lines (an address, a date) is not a run of headings
            after = classify(nxt, body)
            if after is None and len(nxt.text) < len(e.text):
                continue  # a heading introduces text longer than itself
            if after is not None and (after.sure or after.em >= c.em):
                continue  # or a smaller heading: less marked out, never a sure one
        found.append((i, c))
    seen = Counter(_norm(c.e.text) for _, c in found if not c.depth and not c.label)
    found = [(i, c) for i, c in found if c.depth or c.label or seen[_norm(c.e.text)] < REPEATS]
    cands = _drop_label_runs(elems, found)

    if len(author) > 2:
        return _match_author(cands, author)
    _title_groups(cands)
    for c in cands:
        if not c.size_key:
            c.size_key = round(c.e.size * 2) / 2
    rank = {k: min(i + 1, 6) for i, k in enumerate(sorted({_rank_key(c) for c in cands}))}
    return [Found(c.e.key, rank[_rank_key(c)], c.sure, c.why, c.e.text, c.e.page) for c in cands]


def _rank_key(c: _Cand) -> tuple[float, int]:
    """Bigger type first; then unnumbered capitals ("REGULAR MEETING"), then numbers by how
    many parts they have ("5." before "5.1", capitals or not), then capital labels ending in
    a colon ("STAFF RECOMMENDATION:"), then unnumbered mixed case: bold and underlined,
    bold, underlined, italic."""
    if c.depth:
        tier = c.depth
    elif c.label:
        tier = 5
    elif c.caps:
        tier = 0
    else:
        tier = 10 - c.em
    return (-c.size_key, tier)


def _drop_label_runs(elems: list[TextElem], found: list[tuple[int, _Cand]]) -> list[_Cand]:
    """Labels one after the other ("NOES:", "ABSENT:", "ABSTAIN:", "ATTEST:" under a
    resolution, "DATE:", "TO:" atop a memo) are a form or a signature block, not sections."""
    drop: set[int] = set()
    labels = [(i, c) for i, c in found if c.label]
    for (i, a), (j, b) in pairwise(labels):
        between = sum(sum(ch.isalpha() for ch in x.text) for x in elems[i + 1 : j])
        if between < LABEL_RUN_GAP and _style(a.e) == _style(b.e):
            drop.update((i, j))
    return [c for i, c in found if i not in drop]


def _title_groups(cands: list[_Cand]) -> None:
    """Big title lines stacked one over the other share the biggest one's look and level."""
    group: list[_Cand] = []

    def close() -> None:
        if len(group) > 1:
            top = max(round(c.e.size * 2) / 2 for c in group)
            caps = any(c.caps for c in group)
            for c in group:  # one title: one level
                c.size_key, c.caps, c.depth, c.label = top, caps, 0, False
        group.clear()

    for c in cands:
        if not c.big:
            close()
            continue
        if group:
            prev = group[-1].e
            gap = prev.y0 - c.e.y1
            height = max(prev.y1 - prev.y0, c.e.y1 - c.e.y0, 1.0)
            if c.e.page != prev.page or not (-2 <= gap <= TITLE_GAP * height):
                close()
        group.append(c)
    close()


def _match_author(cands: list[_Cand], author: list[tuple[TextElem, int]]) -> list[Found]:
    """With the author's headings as the guide: only their heading styles, at their levels."""
    levels: dict[tuple[float, bool, bool, bool], Counter[int]] = defaultdict(Counter)
    for e, level in author:
        if e.text and e.size:
            levels[_style(e)][level] += 1
    first = min(e.key for e, _ in author)
    top = max(e.size for e, _ in author)
    out: list[Found] = []
    for c in cands:
        if c.big and c.e.key < first and c.e.size >= top:  # the title above their headings
            out.append(Found(c.e.key, 1, c.sure, "a title above the author's headings",
                             c.e.text, c.e.page))  # fmt: skip
            continue
        seen = levels.get(_style(c.e))
        if not seen:
            continue
        level = seen.most_common(1)[0][0]
        out.append(
            Found(c.e.key, level, c.sure, f"{c.why}, like the author's headings", c.e.text,
                  c.e.page)
        )  # fmt: skip
    return out
