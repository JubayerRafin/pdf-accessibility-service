"""Find the visible label of each form field and propose its accessible name.

The page text comes from the same reading the tag writer uses (structure/content.py), so a
label's characters can later be matched to the tags that hold them. Text is grouped into
phrases: runs of characters on one line, split at wide gaps, at fill-in leaders ("____") and
at other fields' boxes. For each field the nearest phrase in the places people put labels is
the candidate:

* text fields, lists and signatures: printed inside the box (often small, top left), to the
  left on the same line, just above, or just below the line;
* check boxes and radio buttons: to the right, else to the left or above;
* a radio group, or check boxes that stand together in a row or a column, also get their
  question: the text to the left of the first box, or just above the group.

A name is "sure" when the label is close and no other label is about as close; anything else
goes to the reviewer with the reason (see FormField.flags).
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

from a11y_engine.forms.fields import FieldRef, meaningful
from a11y_engine.forms.plan import PLACEHOLDER_NAME, FormField, FormWidget, LabelSource
from a11y_engine.pdf.language import reads_as_words
from a11y_engine.structure.content import Char, PageContent

Box = tuple[float, float, float, float]

_LEADER = re.compile(r"[_\.…·]{3,}|-{4,}")
_REQUIRED_WORD = re.compile(r"\(\s*required\s*\)|\brequired\b", re.I)
_LEGEND = re.compile(r"\*[^*]{0,40}\brequired\b|\brequired\b[^*]{0,40}\*|\(\*\)", re.I)
_LEADER_CHARS = set("_.…·-")
BOX_KINDS = ("check", "radio")
# box and bullet glyphs drawn with symbol fonts read as letters ("J", "o"): not label text
_SYMBOL_FONT = re.compile(r"dingbat|wingding|webding|symbol", re.I)
MAX_LABEL = 150
# the form's own furniture, printed in its margins: its number and edition, stock and
# clearance numbers, page numbers. Never the name of a field next to it.
_FURNITURE = re.compile(
    r"^(?:(?:standard|optional)\s+form\s+\S+|(?:[a-z]{1,4}\s+)?form\s+[\w\-]*\d[\w\-]*)"
    r"(?:\s*\(\s*rev(?:ised)?\.?[^)]*\))?(?:\s+page\s+\d+(?:\s+of\s+\d+)?)?$"
    r"|^\(?\s*rev(?:ised)?\.?\s*\d{1,2}[/\-.]\d{2,4}\s*\)?$"
    r"|^previous\s+editions?\s+(?:are\s+|is\s+)?(?:usable|obsolete|not\s+usable|may\s+be\s+used)"
    r"|^nsn[\s:]*\d"
    r"|^omb\s+(?:no|number|control)\b"
    r"|^page\s+\d+(?:\s+of\s+\d+)?$"
    r"|government\s+printing\s+office",
    re.I,
)


@dataclass
class Phrase:
    text: str
    bbox: Box
    size: float
    chars: list[Char] = field(default_factory=list, repr=False)
    starred: bool = False  # an asterisk is part of it or sits right next to it

    @property
    def h(self) -> float:
        return self.bbox[3] - self.bbox[1]

    @property
    def yc(self) -> float:
        return (self.bbox[1] + self.bbox[3]) / 2


@dataclass
class Candidate:
    source: LabelSource
    text: str
    score: float
    near: bool
    phrases: list[Phrase]
    dist: float = -1.0  # distance from the field, for labels two fields compete for
    cut: bool = False  # more text sits right on top of it that was not read with it


def _v_overlap(a: Box, b: Box) -> float:
    return min(a[3], b[3]) - max(a[1], b[1])


def _h_overlap(a: Box, b: Box) -> float:
    return min(a[2], b[2]) - max(a[0], b[0])


def _inside(p: Box, w: Box, tol: float = 1.5) -> bool:
    cx, cy = (p[0] + p[2]) / 2, (p[1] + p[3]) / 2
    return w[0] - tol <= cx <= w[2] + tol and w[1] - tol <= cy <= w[3] + tol


def _union(boxes: list[Box]) -> Box:
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


_BOX_GLYPH = re.compile(r"(^|[\s\-—–:])[J❑□■☐○◯]\s+(?=[A-Z])")


def clean(text: str) -> str:
    t = _BOX_GLYPH.sub(r"\1", text)
    t = _LEADER.sub(" ", t)
    t = re.sub(r"\(\s*required\s*\)", " ", t, flags=re.I)
    t = " ".join(t.split())
    t = t.strip(" :*|–—-•·")
    t = re.sub(r"\s+([:;,\.])", r"\1", t)
    return t.rstrip(":").strip()


def shorten(text: str, limit: int = MAX_LABEL) -> str:
    """Cut a long label at its last sentence end within the limit, else at a word."""
    if len(text) <= limit:
        return text
    head = text[: limit + 1]
    ends = [m.end() for m in re.finditer(r"[\.\?;:](?=\s)", head)]
    if ends and ends[-1] >= 0.6 * limit:
        return head[: ends[-1]].rstrip(" ,;:")
    return head.rsplit(" ", 1)[0].rstrip(" ,;:")


def _bold(p: Phrase) -> bool:
    return sum(c.bold for c in p.chars) * 2 > len(p.chars)


def _labelish(text: str, letters: int = 2) -> bool:
    """Readable words: letters, and no undecodable glyphs (a font without a text map)."""
    if "(cid:" in text or "\ufffd" in text:
        return False
    return sum(ch.isalpha() for ch in text) >= letters


# ------------------------------------------------------------------- phrases


def phrases(content: PageContent, widgets: list[Box]) -> list[Phrase]:
    """Group a page's characters into phrases (see the module notes)."""
    chars = [
        c for c in content.chars if c.upright and c.x1 > c.x0 and not _SYMBOL_FONT.search(c.font)
    ]
    chars.sort(key=lambda c: (-(c.y0 + c.y1) / 2, c.x0))
    lines: list[list[Char]] = []
    centers: list[tuple[float, float]] = []  # (y center, height) per line
    for c in chars:
        yc = (c.y0 + c.y1) / 2
        h = max(c.y1 - c.y0, c.size * 0.6, 1.0)
        for i in range(len(lines) - 1, max(len(lines) - 8, -1), -1):
            lyc, lh = centers[i]
            if abs(lyc - yc) <= 0.35 * max(h, lh):
                lines[i].append(c)
                break
        else:
            lines.append([c])
            centers.append((yc, h))
    out: list[Phrase] = []
    for line in lines:
        line.sort(key=lambda c: c.x0)
        cur: list[Char] = []
        for c in line:
            if cur:
                prev = cur[-1]
                gap = c.x0 - prev.x1
                size = max(prev.size, c.size, 1.0)
                lb: Box = (prev.x1, min(prev.y0, c.y0), c.x0, max(prev.y1, c.y1))
                split = gap > 0.9 * size or any(
                    _h_overlap(lb, w) > -0.5 and _v_overlap(lb, w) > 0.3 * (lb[3] - lb[1])
                    for w in widgets
                    if not (w[0] <= prev.x0 and c.x1 <= w[2])  # both inside one box: no split
                )
                if split:
                    out.extend(_make(cur))
                    cur = []
            cur.append(c)
        if cur:
            out.extend(_make(cur))
    return [p for p in out if p.text]


def _make(chars: list[Char]) -> list[Phrase]:
    """Split at leader runs (3+ underscores or dots), then build each phrase."""
    groups: list[list[Char]] = [[]]
    run: list[Char] = []
    for c in chars:
        if c.text in _LEADER_CHARS:
            run.append(c)
            continue
        if len(run) >= 3:
            groups.append([])
        else:
            groups[-1].extend(run)
        run = []
        groups[-1].append(c)
    if len(run) < 3:
        groups[-1].extend(run)
    out = []
    for group in groups:
        # a space glyph between two letters is a word break wherever their boxes are drawn
        g: list[Char] = []
        between: list[list[Char]] = []  # space glyphs met before each letter
        pending: list[Char] = []
        for c in group:
            if not c.text.strip():
                pending.append(c)
                continue
            between.append(pending)
            g.append(c)
            pending = []
        if not g:
            continue
        gaps = [g[i].x0 - g[i - 1].x1 for i in range(1, len(g))]
        base = _letter_spacing(g, gaps)
        text = ""
        for i, c in enumerate(g):
            if i and not text.endswith(" "):
                prev, em = g[i - 1], max(c.size, 1.0)
                slack = base.get(prev.font, 0.0) - 0.25 * em
                # a space drawn over the previous letter belongs to other text
                spaced = any(s.x0 >= prev.x1 + slack for s in between[i])
                if spaced or gaps[i - 1] - base.get(c.font, 0.0) > 0.18 * em:
                    text += " "
            text += c.text
        starred = "*" in text
        stars = [c for c in g if c.text == "*"]
        real = [c for c in g if c.text != "*"] or g
        out.append(
            Phrase(
                " ".join(text.split()),
                _union([(c.x0, c.y0, c.x1, c.y1) for c in real]),
                max((c.size for c in real), default=0.0) or 0.0,
                g,
                starred or bool(stars),
            )
        )
    return out


def _letter_spacing(g: list[Char], gaps: list[float]) -> dict[str, float]:
    """The usual gap between letters of a word, per font. Some fonts state glyph boxes wider
    than the letters, so neighbours overlap and every gap is clearly negative; a word break
    is then a gap clearly wider than that, not a positive one. Only such fonts get a value
    (below zero), so the plain rule (a gap of 0.18 em) still holds for every other font and
    this only finds breaks it missed."""
    by_font: dict[str, list[float]] = defaultdict(list)
    for i, gap in enumerate(gaps, 1):
        if g[i].font == g[i - 1].font:
            by_font[g[i].font].append(gap)
    out: dict[str, float] = {}
    for font, fg in by_font.items():
        if len(fg) < 4:
            continue
        mid = sorted(fg)[len(fg) // 2]
        size = max(next(c.size for c in g if c.font == font), 1.0)
        if mid < -0.1 * size:
            out[font] = mid
    return out


# ---------------------------------------------------------------- candidates


def _blocked_h(a: Box, b: Box, others: list[Box]) -> bool:
    """Another field's box sits between a and b on the same line."""
    x0, x1 = min(a[2], b[2]), max(a[0], b[0])
    if x1 <= x0:
        return False
    band = (x0, max(a[1], b[1]), x1, min(a[3], b[3]))
    return any(_h_overlap(band, o) > 1 and _v_overlap(band, o) > 0 for o in others)


def _blocked_v(top: Box, bottom: Box, others: list[Box], texts: list[Phrase]) -> bool:
    """Another field's box, or other text, sits between top and bottom."""
    y0, y1 = bottom[3], top[1]
    if y1 <= y0:
        return False
    band = (max(top[0], bottom[0]), y0, min(top[2], bottom[2]), y1)
    if band[2] <= band[0]:
        band = (bottom[0], y0, bottom[2], y1)
    if any(_h_overlap(band, o) > 1 and _v_overlap(band, o) > 1 for o in others):
        return True
    return any(_h_overlap(band, t.bbox) > 1 and _v_overlap(band, t.bbox) > 0.5 for t in texts)


def _text_candidates(
    w: Box, ps: list[Phrase], others: list[Box], allow: tuple[str, ...]
) -> list[Candidate]:
    out: list[Candidate] = []
    ww, wh = w[2] - w[0], w[3] - w[1]
    if "inside" in allow:
        inside = [p for p in ps if _inside(p.bbox, w) and _labelish(p.text)]
        if inside:
            inside.sort(key=lambda p: (-p.yc, p.bbox[0]))
            top = inside[0].yc
            first = [p for p in inside if abs(p.yc - top) < max(p.h, 1.0) * 1.6]
            text = " ".join(p.text for p in first)
            out.append(Candidate("inside", text, 0.0, True, first))
    free = [p for p in ps if not any(_inside(p.bbox, o) for o in others) and not _inside(p.bbox, w)]
    for p in free:
        ph = max(p.h, 1.0)
        vo = _v_overlap(p.bbox, w)
        if "left" in allow and vo >= 0.45 * min(ph, wh) and p.bbox[2] <= w[0] + 0.3 * ph:
            d = max(0.0, w[0] - p.bbox[2])
            if d <= 220 and not _blocked_h(p.bbox, w, others):
                near = d <= max(90.0, 6.0 * p.size)
                out.append(Candidate("left", p.text, d + (0 if near else 20), near, [p]))
        if "right" in allow and vo >= 0.35 * min(ph, wh) and p.bbox[0] >= w[2] - 0.3 * ph:
            d = max(0.0, p.bbox[0] - w[2])
            if d <= 150 and not _blocked_h(w, p.bbox, others):
                near = d <= max(24.0, 2.5 * p.size)
                score = d + (0 if near else 20) + 0.01 * max(0.0, w[3] - p.bbox[3])
                out.append(Candidate("right", p.text, score, near, [p]))
        if "above" in allow and p.yc >= w[3] - 0.1 * ph and not _inside(p.bbox, w, 0.0):
            gap = max(0.0, p.bbox[1] - w[3])
            pw = p.bbox[2] - p.bbox[0]
            over = _h_overlap(p.bbox, w) >= 0.5 * min(pw, ww) and p.bbox[0] < w[2] - 2
            if (
                gap <= max(4.0 * p.size, 34.0)
                and over
                and not _blocked_v(p.bbox, w, others, [q for q in free if q is not p])
            ):
                near = gap <= max(2.4 * p.size, 18.0)
                score = 2 + 1.5 * gap + 0.05 * abs(p.bbox[0] - w[0])
                out.append(Candidate("above", p.text, score + (0 if near else 15), near, [p], gap))
        if "below" in allow and p.bbox[3] <= w[1] + 0.35 * ph:
            gap = max(0.0, w[1] - p.bbox[3])
            starts_under = w[0] - 8 <= p.bbox[0] < w[2] - 2
            if (
                gap <= 1.6 * p.size + 4
                and starts_under
                and not _blocked_v(w, p.bbox, others, [q for q in free if q is not p])
            ):
                out.append(Candidate("below", p.text, 12 + 3 * gap, gap <= p.size, [p], gap))
    # a label above that runs on in a second phrase on the same line ("1 Name" "(as shown...)")
    for c in out:
        if c.source != "above":
            continue
        p = c.phrases[0]
        more = [
            q
            for q in free
            if q is not p
            and abs(q.yc - p.yc) < 0.4 * max(p.h, 1.0)
            and q.bbox[0] > p.bbox[2]
            and q.bbox[0] < w[2]
            and q.bbox[0] - p.bbox[2] < 3 * max(p.size, 1.0)
        ]
        if more:
            more.sort(key=lambda q: q.bbox[0])
            c.phrases = [p, *more]
            c.text = " ".join(q.text for q in c.phrases)
    # a choice that ends on a dash goes on along its line ("Yes —" "Check one of ...")
    for c in out:
        p = c.phrases[-1]
        if c.source != "right" or not p.text.rstrip().endswith(("-", "\u2014", "\u2013")):
            continue
        more = [
            q
            for q in free
            if q is not p
            and abs(q.yc - p.yc) < 0.4 * max(p.h, 1.0)
            and 0 <= q.bbox[0] - p.bbox[2] < 3 * max(p.size, 1.0)
            and not _blocked_h(p.bbox, q.bbox, others)
        ]
        if more:
            q = min(more, key=lambda q: q.bbox[0])
            c.phrases.append(q)
            c.text = f"{c.text} {q.text}"
    for c in out:
        _continue_lines(c, free, others)
        if c.source == "above":
            _spanning_header(c, free)
            head = c.phrases[0]
            c.cut = len(c.phrases) == 1 and any(
                q is not head
                and -0.35 * max(head.size, 1.0)
                <= q.bbox[1] - head.bbox[3]
                <= 0.6 * max(head.size, 1.0)
                and _h_overlap(q.bbox, head.bbox) >= 0.6 * (head.bbox[2] - head.bbox[0])
                and not q.text.rstrip().endswith((".", ":", "?"))
                for q in free
            )
    need = 1 if allow[0] == "right" else 2  # box choices can be short: "C#", "A"
    return [c for c in out if _labelish(c.text, need) and not furniture(c.text)]


def furniture(text: str) -> bool:
    """The form's number, edition or page number, not a label (see _FURNITURE)."""
    return bool(_FURNITURE.search(clean(text)))


def _spanning_header(c: Candidate, free: list[Phrase]) -> None:
    """A short column header under a header that spans several columns ("FROM" over
    "Year Month Day") reads with it: "FROM Year"."""
    p = c.phrases[0]
    if len(p.text.split()) > 3:
        return
    h = max(p.h, 1.0)
    line = [q for q in free if abs(q.yc - p.yc) < 0.4 * h]
    band = [
        q
        for q in free
        if -0.3 * h <= q.bbox[1] - p.bbox[3] <= 1.5 * max(p.size, 1.0) + 8 and q.yc > p.yc + 0.5 * h
    ]
    if not band:
        return
    band = [q for q in band if len(q.text.split()) <= 6]  # headers are short; sentences aren't
    if not band:
        return

    def center(r: Phrase) -> float:
        return (r.bbox[0] + r.bbox[2]) / 2

    def nearest(r: Phrase) -> Phrase:
        return min(band, key=lambda q: abs(center(q) - center(r)))

    q = nearest(p)
    if abs(center(q) - center(p)) > 4 * max(q.bbox[2] - q.bbox[0], 30.0):
        return
    if abs(q.size - p.size) > 1.0 or _bold(q) != _bold(p):
        return  # a section heading, not a header over columns
    group = [r for r in line if nearest(r) is q]
    # a header sits over the middle of its columns, not off to one side
    if len(group) >= 2 and min(map(center, group)) <= center(q) <= max(map(center, group)):
        c.phrases.insert(0, q)
        c.text = f"{q.text} {c.text}"


def _continue_lines(c: Candidate, free: list[Phrase], others: list[Box]) -> None:
    """A label that wraps: lines tightly stacked under it (options) or over it (labels above)."""
    if c.source not in ("right", "above"):
        return
    for _ in range(3):
        widest = max(p.bbox[2] - p.bbox[0] for p in c.phrases)
        if c.source == "above":
            edge = c.phrases[0]
            nxt = [
                q
                for q in free
                if q not in c.phrases
                and -0.35 * max(edge.size, 1.0)
                <= q.bbox[1] - edge.bbox[3]
                <= 0.6 * max(edge.size, 1.0)
                and q.yc > edge.yc + 0.5 * max(edge.h, 1.0)
                and _h_overlap(q.bbox, edge.bbox)
                >= 0.5 * min(q.bbox[2] - q.bbox[0], edge.bbox[2] - edge.bbox[0])
                and abs(q.size - edge.size) < 1.0
                and q.bbox[2] - q.bbox[0] <= 2.5 * widest
                and _bold(q) == _bold(edge)
                and not q.text.rstrip().endswith((".", ":", "?"))
            ]
            if not nxt:
                return
            q = max(nxt, key=lambda q: q.bbox[1])
            c.phrases.insert(0, q)
            c.text = f"{q.text} {c.text}"
        else:
            edge = c.phrases[-1]
            nxt = [
                q
                for q in free
                if q not in c.phrases
                and -0.35 * max(edge.size, 1.0)
                <= edge.bbox[1] - q.bbox[3]
                <= 0.6 * max(edge.size, 1.0)
                and q.yc < edge.yc - 0.5 * max(edge.h, 1.0)
                and abs(q.bbox[0] - c.phrases[0].bbox[0]) <= 3
                and abs(q.size - edge.size) < 1.5
                # the next choice of a list of boxes is not a continuation
                and not any(
                    _v_overlap(o, q.bbox) > 0 and -0.5 * (o[2] - o[0]) <= q.bbox[0] - o[2] <= 30
                    for o in others
                )
            ]
            if not nxt or edge.text.rstrip().endswith((".", ":", "?")):
                return
            q = min(nxt, key=lambda q: -q.bbox[3])
            c.phrases.append(q)
            c.text = f"{c.text} {q.text}"


def _core(c: Candidate) -> Phrase:
    """The line of a label nearest its field (a header over it is shared on purpose)."""
    if c.source == "below":
        return max(c.phrases, key=lambda p: p.yc)
    return min(c.phrases, key=lambda p: p.yc)


def _resolve_conflicts(cands: dict[str, list[Candidate]]) -> None:
    """A label between two fields (under one, over the next) belongs to the one it is
    closer to; the other field drops it and takes its next best label."""
    for _ in range(3):
        owner: dict[int, tuple[float, str]] = {}
        for fid, cs in cands.items():
            if not cs:
                continue
            best = min(cs, key=lambda c: c.score)
            if best.source not in ("above", "below"):
                continue
            core = _core(best)
            prev = owner.get(id(core))
            if prev is None or best.dist < prev[0]:
                owner[id(core)] = (best.dist, fid)
        changed = False
        for fid, cs in cands.items():
            if not cs:
                continue
            best = min(cs, key=lambda c: c.score)
            if best.source not in ("above", "below"):
                continue
            mine = owner.get(id(_core(best)))
            # only a label taken from one side by another field is given up
            if (
                mine is not None
                and mine[1] != fid
                and _claimed_from_other_side(cands, mine[1], best)
            ):
                cs.remove(best)
                changed = True
        if not changed:
            return


def _claimed_from_other_side(
    cands: dict[str, list[Candidate]], other: str, mine: Candidate
) -> bool:
    theirs = min(cands[other], key=lambda c: c.score)
    return theirs.source != mine.source


def _pick(cands: list[Candidate]) -> tuple[Candidate | None, bool]:
    """The best candidate, and whether another one with different text is about as close."""
    if not cands:
        return None, False
    cands = sorted(cands, key=lambda c: c.score)
    best = cands[0]
    rival = next((c for c in cands[1:] if clean(c.text) != clean(best.text)), None)
    ambiguous = (
        rival is not None
        and best.source != "inside"
        and rival.score - best.score < 4
        and not (best.source == "left" and rival.source in ("above", "below") and best.near)
    )
    return best, ambiguous


_SIGN_LINE = re.compile(
    r"^\(?\s*(?:signature|date|initials?|printed name|print name|name|title)\b", re.I
)


def _below_doubts(
    refs: list[FieldRef], best_of: dict[str, Candidate], cands: dict[str, list[Candidate]]
) -> None:
    """On a page whose labels mostly sit over or beside their fields, text found under a
    field is often the next field's label ("12A. Basic Pay" under the "8. Pay Plan" box) or
    a section heading: a person checks it. Forms that print labels under the line
    (signature blocks, character sheets) have mostly such labels and are left as they are."""
    count: dict[int, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    page_of: dict[str, int] = {}
    for r in refs:
        f = r.info
        assert f is not None
        b = best_of.get(f.id)
        vis = [w for w in f.widgets if not w.hidden]
        if b is not None and vis:
            page_of[f.id] = vis[0].page
            count[vis[0].page][b.source] += 1
    over: dict[int, set[int]] = defaultdict(set)  # phrases over some field, by page
    for fid, cs in cands.items():
        for c in cs:
            if c.source == "above" and fid in page_of:
                over[page_of[fid]].add(id(_core(c)))
    for r in refs:
        f = r.info
        assert f is not None
        b = best_of.get(f.id)
        if b is None or b.source != "below" or f.source != "below":
            continue
        n = count[page_of[f.id]]
        if n["above"] + n["left"] + n["inside"] < 2 * n["below"]:
            continue
        if _SIGN_LINE.match(f.label):
            continue  # "Signature", "Date" under a line: the usual place for them
        f.flags.append("between" if id(_core(b)) in over[page_of[f.id]] else "under")


def _with_cell_question(
    best: Candidate | None, w: Box, ps: list[Phrase], others: list[Box]
) -> tuple[Candidate | None, bool]:
    """A short code in capitals just left of the box ("CSA", "$") is a prefix of what is
    typed, not the field's name: the question printed above both in the same cell ("If you
    are retired, give your claim number.") is. Returns the question and the code together,
    to be checked by a person."""
    if best is None or best.source != "left":
        return best, False
    words = clean(best.text).split()
    if len(words) != 1 or sum(ch.isalpha() for ch in words[0]) > 4:
        return best, False
    if any(ch.islower() for ch in words[0]):
        return best, False  # a short word ("Le", "To", "At") is a label; codes are capitals
    code = best.phrases[0]
    rest = [p for p in ps if p is not code]
    above = [
        c
        for c in _text_candidates(_union([code.bbox, w]), rest, others, ("above",))
        if c.near and abs(c.phrases[-1].bbox[0] - code.bbox[0]) <= 2 * max(code.size, 1.0)
    ]
    if not above:
        return best, False
    q = min(above, key=lambda c: c.score)
    lines = list(q.phrases)
    for _ in range(3):  # the question's earlier lines, flush left in the same cell
        top = lines[0]
        up = [
            r
            for r in rest
            if r not in lines
            and abs(r.bbox[0] - top.bbox[0]) <= 2
            and 0 <= r.bbox[1] - top.bbox[3] <= 0.6 * max(top.size, 1.0)
            and abs(r.size - top.size) < 1.0
            and not r.text.rstrip().endswith((".", ":", "?"))
        ]
        if not up:
            break
        lines.insert(0, min(up, key=lambda r: r.bbox[1]))
    text = " ".join(r.text for r in lines)
    return Candidate("above", f"{text} {best.text}", q.score, True, [*lines, code]), True


# ------------------------------------------------------------------ labelling


def _from_name(name: str) -> str:
    """A readable guess from an internal name such as "Applicant_LastName[0]"."""
    last = name.rsplit(".", 1)[-1]
    last = re.sub(r"\[\d+\]", "", last)
    last = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", last)
    last = re.sub(r"[_\-]+", " ", last)
    last = " ".join(last.split())
    if not meaningful(last) or len(last) < 3:
        return ""
    return last[:1].upper() + last[1:]


def _finish(f: FormField, cand: Candidate | None, ambiguous: bool, legend: bool) -> None:
    if cand is None:
        return
    raw = cand.text
    label = clean(raw)
    if len(label) > MAX_LABEL:
        label = shorten(label)
        f.flags.append("long")
    if not _labelish(label):
        return
    f.label = label
    f.source = cand.source
    if _REQUIRED_WORD.search(raw) or (legend and any(p.starred for p in cand.phrases)):
        f.required = True
    if not cand.near:
        f.flags.append("far")
    if cand.cut and len(label.split()) <= 2:
        f.flags.append("partial")  # the last line of a label that wraps ("Basis")
    if re.search(r"[^\W\d_]-$", raw.rstrip()):
        f.flags.append("partial")  # a word broken over lines ("Shares desig-"): cut short
    if ambiguous:
        f.flags.append("ambiguous")


def label_fields(refs: list[FieldRef], pages: list[PageContent]) -> dict[str, list[Phrase]]:
    """Fill each field's label, source, flags and options in place.

    Returns the phrases chosen for each field id (the label's characters), so the tags can
    put the field next to its label.
    """
    by_page: dict[int, list[tuple[FieldRef, int, FormWidget]]] = defaultdict(list)
    for r in refs:
        assert r.info is not None
        for i, w in enumerate(r.info.widgets):
            by_page[w.page].append((r, i, w))
    page_phrases: dict[int, list[Phrase]] = {}
    for pi, items in by_page.items():
        if pi < len(pages):
            boxes = [w.bbox for _, _, w in items if not w.hidden]
            page_phrases[pi] = phrases(pages[pi], boxes)
    # a page whose text doesn't read as words (glyph numbers from a font with no text map)
    # gives no labels: names come from the internal names instead, and a person checks them
    unreadable = {
        pi
        for pi, ps in page_phrases.items()
        if reads_as_words("\n".join(p.text for p in ps)) is False
    }
    for pi in unreadable:
        page_phrases[pi] = []
    legend = any(_LEGEND.search(p.text) for ps in page_phrases.values() for p in ps)
    chosen: dict[str, list[Phrase]] = {}

    def others_of(pi: int, w: FormWidget) -> list[Box]:
        return [x.bbox for _, _, x in by_page[pi] if x is not w and not x.hidden]

    # options of check boxes and radio buttons, one per widget
    options: dict[tuple[str, int], Candidate] = {}
    for r in refs:
        f = r.info
        assert f is not None
        if f.kind not in BOX_KINDS:
            continue
        for i, w in enumerate(f.widgets):
            ps = page_phrases.get(w.page, [])
            cands = _text_candidates(w.bbox, ps, others_of(w.page, w), ("right", "left", "above"))
            for c in cands:
                if c.source == "left":
                    c.score += 8
                elif c.source == "above":
                    c.score += 10
            best, _ = _pick(cands)
            if best is not None:
                options[(f.id, i)] = best

    groups = _box_groups(refs)
    best_of: dict[str, Candidate] = {}
    text_cands: dict[str, list[Candidate]] = {}
    for r in refs:
        f = r.info
        assert f is not None
        visible = [w for w in f.widgets if not w.hidden]
        if f.kind not in BOX_KINDS and f.kind != "push" and visible:
            w = visible[0]
            text_cands[f.id] = _text_candidates(
                w.bbox,
                page_phrases.get(w.page, []),
                others_of(w.page, w),
                ("inside", "left", "above", "below"),
            )
    _resolve_conflicts(text_cands)
    widget_of = {(r.info.id, i): w for r in refs if r.info for i, w in enumerate(r.info.widgets)}
    for r in refs:
        f = r.info
        assert f is not None
        author = meaningful(f.author_tu, f.name)
        visible = [w for w in f.widgets if not w.hidden]
        if f.kind == "push":
            _push(r, f)
        elif f.kind in BOX_KINDS:
            _boxes(f, options, groups, widget_of, page_phrases, legend, chosen)
        elif visible:
            best, ambiguous = _pick(text_cands.get(f.id, []))
            w = visible[0]
            best, prefixed = _with_cell_question(
                best, w.bbox, page_phrases.get(w.page, []), others_of(w.page, w)
            )
            _finish(f, best, ambiguous, legend)
            if prefixed and f.label:
                f.flags.append("prefix")
            if best is not None and f.label:
                chosen[f.id] = best.phrases
                best_of[f.id] = best
        if author:
            # the author's tooltip wins; what we found on the page stays in the plan for
            # the reviewer (options, group) but the name is the author's
            f.label, f.source = f.author_tu, "author"
            f.flags = [x for x in f.flags if x == "no_options"]
        elif not f.label:
            guess = _from_name(f.name)
            if guess:
                f.label, f.source = guess, "name"
                f.flags.append("from_name")
            else:
                f.source = "none"
                f.flags.append("no_label")
        if f.source != "author" and any(w.page in unreadable for w in f.widgets):
            f.flags.append("unreadable")
        if all(w.hidden for w in f.widgets):
            f.flags = []
            if not f.label:
                f.label, f.source = "Hidden field", "name"
    _below_doubts(refs, best_of, text_cands)
    _columns(refs, best_of)
    _disambiguate(refs, page_phrases)
    for r in refs:
        f = r.info
        assert f is not None
        hidden = all(w.hidden for w in f.widgets)
        if (
            not hidden
            and f.source not in ("author", "name", "none")
            and _partial(f.group or f.label)
            and "partial" not in f.flags
        ):
            f.flags.append("partial")
        if not hidden and f.source not in ("author", "name", "none"):
            for flag in _doubts(f):
                if flag not in f.flags:
                    f.flags.append(flag)
        if hidden or f.source == "author":
            f.needs_review = False
        else:
            f.needs_review = f.source in ("none", "name") or bool(f.flags)
        if f.source == "none":
            f.label = ""
    return chosen


_LOOSE_END = frozenset(
    [
        "a",
        "an",
        "and",
        "as",
        "at",
        "by",
        "for",
        "from",
        "in",
        "into",
        "of",
        "on",
        "or",
        "the",
        "to",
        "with",
        "your",
        "their",
        "his",
        "her",
        "its",
    ]
)


def _partial(text: str) -> bool:
    """A label that starts mid-sentence or stops on a small word was likely cut from a longer
    line: 'year?', 'Place an "X" in the', 'resignation/'."""
    first = next((c for c in text if c.isalpha()), "")
    words = re.findall(r"[A-Za-z]+", text)
    return (
        bool(first and first.islower())
        or bool(words and words[-1].lower() in _LOOSE_END)
        or text.rstrip().endswith(("/", "&", "+"))
    )


# an item number in front of a label: "13.", "5-A.", "12B.", "1)"
_ITEM_NO = re.compile(r"(?:^|(?<=\s)|(?<=[a-z\)]))\d{1,3}(?:-?[A-Z])?\s?[\.\)](?=\s?[A-Z]|\s*$)")
# a legend of codes: "1 - Permanent 3 - Indefinite", "1 = Yes 2 = No"
_CODE_LEGEND = re.compile(r"\b\d{1,2}\s*[-=\u2013]\s*[A-Za-z].*\b\d{1,2}\s*[-=\u2013]\s*[A-Za-z]")
_PART_HEADING = re.compile(r"^(?:part|section)\s+[A-Z0-9]{1,3}\b", re.I)


def _doubts(f: FormField) -> list[str]:
    """Signs that a label found near a field is not that field's name: several numbered
    items read together, a legend of codes, or a section heading."""
    out = []
    text = f.group or f.label
    own = text.split(": ", 1)[0] if f.group else text
    if len(_ITEM_NO.findall(own)) >= 2 or _CODE_LEGEND.search(own):
        out.append("several")
    if _PART_HEADING.match(own):
        out.append("heading")
    return out


def _push(r: FieldRef, f: FormField) -> None:
    caption = ""
    for _, w in r.widgets:
        mk = w.get("/MK")
        if mk is not None and "/CA" in mk:
            caption = " ".join(str(mk.CA).split())
            break
    if _labelish(caption):
        f.label, f.source = clean(caption), "inside"
    else:
        f.flags.append("push_button")


def _boxes(
    f: FormField,
    options: dict[tuple[str, int], Candidate],
    groups: dict[str, list[tuple[str, int]]],
    widget_of: dict[tuple[str, int], FormWidget],
    page_phrases: dict[int, list[Phrase]],
    legend: bool,
    chosen: dict[str, list[Phrase]],
) -> None:
    opt_texts: list[str] = []
    for i, w in enumerate(f.widgets):
        c = options.get((f.id, i))
        text = clean(c.text) if c is not None else ""
        if text and not _labelish(text, 1):
            text = ""
        if not text and meaningful(w.state) and not w.state.isdigit():
            text = w.state
        w.option = shorten(text)
        if text:
            opt_texts.append(text)
    members = groups.get(f.id, [(f.id, i) for i in range(len(f.widgets))])
    question = _question(members, widget_of, options, page_phrases)
    if f.kind == "radio" and len(f.widgets) > 1:
        if question is not None:
            _finish(f, question, False, legend)
            f.group = f.label
            chosen[f.id] = question.phrases
        else:
            f.flags.append("no_question")
        if not opt_texts:
            f.flags.append("no_options")
        return
    # a single box: its own label, with the group's question in front when it has one
    c = options.get((f.id, 0))
    if c is None:
        if question is not None:
            _finish(f, question, False, legend)
            chosen[f.id] = question.phrases
        return
    _finish(f, c, False, legend)
    chosen[f.id] = c.phrases
    if question is not None and len(members) > 1 and f.label:
        q = clean(question.text)
        if q and q.lower() != f.label.lower():
            f.group = q[:80]
            f.label = f"{f.group}: {f.label}"
            if _REQUIRED_WORD.search(question.text) or (
                legend and any(p.starred for p in question.phrases)
            ):
                f.required = True


def _box_groups(refs: list[FieldRef]) -> dict[str, list[tuple[str, int]]]:
    """Check boxes that stand together: one row first, else one column."""
    boxes: list[tuple[str, int, FormWidget]] = []
    for r in refs:
        f = r.info
        assert f is not None
        if f.kind == "check" or (f.kind == "radio" and len(f.widgets) == 1):
            for i, w in enumerate(f.widgets):
                if not w.hidden:
                    boxes.append((f.id, i, w))
    parent = list(range(len(boxes)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    in_row: set[int] = set()
    for a in range(len(boxes)):
        for b in range(a + 1, len(boxes)):
            wa, wb = boxes[a][2], boxes[b][2]
            if wa.page != wb.page:
                continue
            ha = wa.bbox[3] - wa.bbox[1]
            same_line = abs((wa.bbox[1] + wa.bbox[3]) / 2 - (wb.bbox[1] + wb.bbox[3]) / 2) <= max(
                3.0, 0.3 * ha
            )
            gap = max(wa.bbox[0], wb.bbox[0]) - min(wa.bbox[2], wb.bbox[2])
            if (
                same_line
                and gap <= 320
                and not any(
                    o is not wa
                    and o is not wb
                    and o.page == wa.page
                    and _h_overlap(
                        o.bbox, (min(wa.bbox[2], wb.bbox[2]), 0, max(wa.bbox[0], wb.bbox[0]), 1)
                    )
                    > 0
                    and _v_overlap(o.bbox, wa.bbox) > 0
                    for _, _, o in boxes
                )
            ):
                parent[find(a)] = find(b)
                in_row |= {a, b}
    for a in range(len(boxes)):
        for b in range(a + 1, len(boxes)):
            if a in in_row or b in in_row:
                continue
            wa, wb = boxes[a][2], boxes[b][2]
            if wa.page != wb.page:
                continue
            ha = wa.bbox[3] - wa.bbox[1]
            same_col = abs(wa.bbox[0] - wb.bbox[0]) <= 4
            vgap = max(wa.bbox[1], wb.bbox[1]) - min(wa.bbox[3], wb.bbox[3])
            if same_col and vgap <= max(2.5 * ha, 16):
                parent[find(a)] = find(b)
    sets: dict[int, list[tuple[str, int]]] = defaultdict(list)
    for i, (fid, wi, _) in enumerate(boxes):
        sets[find(i)].append((fid, wi))
    out: dict[str, list[tuple[str, int]]] = {}
    for members in sets.values():
        if len(members) > 1:
            for fid, _ in members:
                out[fid] = members
    return out


def _question(
    members: list[tuple[str, int]],
    widget_of: dict[tuple[str, int], FormWidget],
    options: dict[tuple[str, int], Candidate],
    page_phrases: dict[int, list[Phrase]],
) -> Candidate | None:
    """The text a group of boxes answers: left of the first box, or just above the group."""
    ws = [widget_of[k] for k in members if k in widget_of and not widget_of[k].hidden]
    if not ws:
        return None
    page = ws[0].page
    boxes = [w.bbox for w in ws if w.page == page]
    ps = page_phrases.get(page, [])
    # the group's own choices are not its question; another box's choice can be: a choice
    # that asks a follow-up ("Yes — Check one of the statements ...") over a row of boxes
    own = set(members)
    taken = {id(p) for k, c in options.items() for p in (c.phrases if k in own else c.phrases[:1])}
    foreign = [
        w.bbox for k, w in widget_of.items() if k not in members and w.page == page and not w.hidden
    ]
    u = _union(boxes)
    first = min(boxes, key=lambda b: (-round(b[3]), b[0]))
    best: Candidate | None = None
    for p in ps:
        if id(p) in taken or not _labelish(p.text) or furniture(p.text):
            continue
        ph = max(p.h, 1.0)
        level = _v_overlap(p.bbox, first) >= 0.35 * min(ph, first[3] - first[1])
        if level and p.bbox[2] <= first[0] + 2:
            d = first[0] - p.bbox[2]
            between = (p.bbox[2], first[1], first[0], first[3])
            blocked = any(
                _h_overlap(between, b) > 1 and _v_overlap(between, b) > 1 for b in foreign
            )
            if (
                d <= 260
                and not blocked
                and not any(_h_overlap(between, b) > 1 for b in boxes if b != first)
            ):
                c = Candidate("left", p.text, 0.25 * d, d <= 80, [p])
                if best is None or c.score < best.score:
                    best = c
        elif p.bbox[1] >= u[3] - 0.3 * ph and _h_overlap(p.bbox, (u[0] - 40, 0, u[2], 1)) > 0:
            gap = p.bbox[1] - u[3]
            pw = p.bbox[2] - p.bbox[0]
            # text over another field's box is that field's label ("25. Agency Use" beside
            # the "26. Veterans Pref for RIF" boxes)
            labels_other = any(
                _h_overlap(p.bbox, b) > 0.3 * pw
                and _h_overlap(p.bbox, u) < 0.3 * pw
                and -1 <= p.bbox[1] - b[3] <= max(3 * p.size, 22)
                for b in foreign
            )
            if (
                gap <= max(3 * p.size, 22)
                and not labels_other
                and not _blocked_v(p.bbox, u, foreign, [])
            ):
                c = Candidate("above", p.text, 10 + 1.5 * gap, gap <= 2 * p.size + 4, [p])
                if best is None or c.score < best.score:
                    best = c
    return best


def _columns(refs: list[FieldRef], best_of: dict[str, Candidate]) -> None:
    """Boxes stacked in a column under one header (rows of a table on a form): the ones
    without a label of their own are named by the header and their row number."""
    items: list[tuple[FormField, FormWidget]] = []
    for r in refs:
        f = r.info
        assert f is not None
        if f.kind in ("text", "choice", "list") and f.source != "author":
            vis = [w for w in f.widgets if not w.hidden]
            if vis:
                items.append((f, vis[0]))
    parent = list(range(len(items)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for a in range(len(items)):
        for b in range(a + 1, len(items)):
            wa, wb = items[a][1], items[b][1]
            if wa.page != wb.page or abs(wa.bbox[0] - wb.bbox[0]) > 3:
                continue
            if abs(wa.bbox[2] - wb.bbox[2]) > 3:
                continue
            ha, hb = wa.bbox[3] - wa.bbox[1], wb.bbox[3] - wb.bbox[1]
            if abs(ha - hb) > 0.5 * max(ha, hb):
                continue  # rows of one table have about the same height
            up, down = (wa, wb) if wa.bbox[3] >= wb.bbox[3] else (wb, wa)
            gap = up.bbox[1] - down.bbox[3]
            if -1 <= gap <= min(26.0, max(8.0, 0.6 * (up.bbox[3] - up.bbox[1]))):
                parent[find(a)] = find(b)
    clusters: dict[int, list[tuple[FormField, FormWidget]]] = defaultdict(list)
    for i, it in enumerate(items):
        clusters[find(i)].append(it)
    for stack in clusters.values():
        stack.sort(key=lambda it: -it[1].bbox[3])
        if len(stack) < 2:
            continue
        top = stack[0][0]
        top_best = best_of.get(top.id)
        if top_best is None or top.source not in ("above", "inside") or not top_best.near:
            continue
        header = top.label

        def own(g: FormField, header: str = header) -> str:
            b = best_of.get(g.id)
            if b is None or not b.near or g.source not in ("above", "inside", "left"):
                return ""
            if "shared" in g.flags or clean(b.text).lower() == header.lower():
                return ""
            return clean(b.text)

        lacking = [g for g, _ in stack[1:] if not own(g)]
        if not lacking:
            continue
        for k, (g, _) in enumerate(stack, 1):
            note = own(g) if k > 1 else ""
            g.label = f"{header}, row {k}" + (f" {note}" if note else "")
            g.source = top.source
            g.flags = [x for x in g.flags if x == "long"]


def _disambiguate(refs: list[FieldRef], page_phrases: dict[int, list[Phrase]]) -> None:
    """Fields that would sound the same get the text to their right ("Initial: I agree to
    relocate..."), or else a number and a review flag."""
    same: dict[str, list[FormField]] = defaultdict(list)
    for r in refs:
        f = r.info
        assert f is not None
        if f.label and f.source not in ("author", "none") and f.kind not in ("radio", "push"):
            same[f.label.lower()].append(f)
    for fields in same.values():
        if len(fields) < 2:
            continue
        fields.sort(key=lambda x: (x.widgets[0].page, -x.widgets[0].bbox[3], x.widgets[0].bbox[0]))
        rights: list[str] = []
        for f in fields:
            w = f.widgets[0]
            ps = page_phrases.get(w.page, [])
            near = [
                p
                for p in ps
                if p.bbox[0] >= w.bbox[2] - 1
                and p.bbox[0] - w.bbox[2] <= 80
                and _v_overlap(p.bbox, w.bbox) > 0.3 * max(p.h, 1.0)
                and _labelish(p.text)
            ]
            near.sort(key=lambda p: (-p.yc, p.bbox[0]))
            rights.append(clean(near[0].text) if near else "")
        if all(rights) and len({r.lower() for r in rights}) == len(rights):
            for f, right in zip(fields, rights, strict=True):
                f.label = f"{f.label}: {shorten(right, 80)}"
            continue
        for n, f in enumerate(fields, 1):
            f.label = f"{f.label} ({n} of {len(fields)})"
            f.flags.append("shared")


def placeholder(f: FormField) -> str:
    return f.label or PLACEHOLDER_NAME
