"""The checks on a Word document, in the order of Microsoft's Accessibility Checker (errors,
warnings, tips), with the WCAG reason behind each. Each finding names where it is in plain
words; none of them changes the file."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from itertools import pairwise
from typing import Any

from a11y_engine.word.model import WordDoc, on, wq, wval
from a11y_engine.word.package import NS

# rule id -> (severity, words for a client and reviewer)
RULES: dict[str, tuple[str, str]] = {
    "missing_alt": ("error", "Picture or object without alternative text"),
    "table_no_header": ("error", "Table without a header row"),
    "no_title": ("error", "Document title is missing"),
    "no_language": ("error", "Document language is not set"),
    "control_no_title": ("error", "Form control without a title"),
    "complex_table": ("warning", "Table with merged or split cells"),
    "nested_table": ("warning", "Table inside another table"),
    "empty_table_rows": ("warning", "Table with blank rows"),
    "floating_object": ("warning", "Object not in line with text (reading order may be wrong)"),
    "unclear_link": ("warning", "Link text that does not say where it goes"),
    "low_contrast": ("warning", "Text colour with too little contrast"),
    "tracked_changes": ("warning", "Tracked changes are still in the document"),
    "no_headings": ("tip", "No headings to move around the document"),
    "skipped_heading": ("tip", "Heading levels are skipped"),
    "fake_heading": ("tip", "Text that looks like a heading but is not marked as one"),
    "long_heading": ("tip", "Heading is very long"),
    "blank_lines": ("tip", "Blank lines used for spacing"),
    "typed_list": ("tip", "List typed by hand instead of a real list"),
    "auto_alt": ("tip", "Alternative text looks like a file name or an automatic caption"),
}

SEVERITY_ORDER = {"error": 0, "warning": 1, "tip": 2}

_UNCLEAR = {
    "click here",
    "here",
    "click",
    "link",
    "this link",
    "more",
    "read more",
    "learn more",
    "more info",
    "more information",
    "this",
    "this page",
    "website",
    "web site",
    "go",
    "details",
    "download",
    "info",
}
_URL = re.compile(r"^(https?://|www\.)\S+$", re.I)
_AUTO_ALT = re.compile(
    r"(description automatically generated|^(picture|image|graphic|figure|chart|diagram|"
    r"img|screenshot|photo)\s*\d*$|\.(png|jpe?g|gif|bmp|tiff?|emf|wmf|svg)$|^[a-z]:\\|^/)",
    re.I,
)
_BULLET = re.compile(
    r"^\s*([•●▪■◦○◆►✓✔·\-\*–]|\(?\d{1,2}[.)]|\(?[a-z][.)]|\(?[ivx]{1,4}[.)])\s+\S", re.I
)


@dataclass
class Finding:
    rule: str
    where: str
    detail: str = ""
    # filled by the fixer
    fixed: bool = False
    needs_review: bool = False
    fix: str = ""
    # set when stored: a stable id for the review console, and the reviewer's confirmation
    id: str = ""
    confirmed: bool = False

    @property
    def severity(self) -> str:
        return RULES[self.rule][0]

    @property
    def words(self) -> str:
        return RULES[self.rule][1]

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["severity"] = self.severity
        d["words"] = self.words
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Finding:
        keys = ("rule", "where", "detail", "fixed", "needs_review", "fix", "id", "confirmed")
        f = cls(**{k: d[k] for k in keys if k in d})
        if f.rule not in RULES:
            raise ValueError(f"unknown Word rule {f.rule}")
        return f

    def open(self) -> str | None:
        """What a reviewer still has to look at, or None when the fix needs nothing more."""
        if self.confirmed or (self.fixed and not self.needs_review):
            return None
        head = f"Word: {self.words} ({self.where})"
        if self.fixed:
            return f"{head}. Fixed: {self.fix} Please check."
        return f"{head}. {self.detail}".rstrip(". ") + "."


@dataclass
class CheckResult:
    findings: list[Finding] = field(default_factory=list)

    def count(self, severity: str | None = None) -> int:
        return sum(1 for f in self.findings if severity is None or f.severity == severity)

    def by_rule(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for f in self.findings:
            out[f.rule] = out.get(f.rule, 0) + 1
        return out


def open_items_of(data: dict[str, Any] | None) -> list[str]:
    """The reviewer's open items from a stored Word report (plans/<id>-word.json)."""
    if not data:
        return []
    out = []
    for d in data.get("before", []):
        msg = Finding.from_dict(d).open()
        if msg is not None:
            out.append(msg)
    return out


def _quote(text: str, n: int = 60) -> str:
    text = " ".join(text.split())
    return f"“{text[:n]}…”" if len(text) > n else f"“{text}”"


def _object_name(kind: str) -> str:
    return {
        "picture": "picture",
        "vml-picture": "picture",
        "chart": "chart",
        "diagram": "SmartArt graphic",
        "shape": "shape",
        "group": "group of shapes",
        "object": "object",
        "textbox": "text box",
    }.get(kind, "object")


def needs_alt(kind: str) -> bool:
    return kind not in ("textbox", "group")


def check(doc: WordDoc) -> CheckResult:
    res = CheckResult()
    add = res.findings.append

    # --- errors
    for d in doc.drawings:
        if not needs_alt(d.kind) or d.decorative:
            continue
        where = f"{_object_name(d.kind)} {d.index}"
        if not d.alt:
            add(Finding("missing_alt", where, "Add a short description, or mark it as decorative."))
        elif _AUTO_ALT.search(d.alt):
            add(Finding("auto_alt", where, f"It reads {_quote(d.alt)}."))
    for t in doc.tables:
        if t.rows < 2 or t.cols < 2:
            continue  # a one-row or one-column table is most likely used for layout
        if not t.header:
            add(
                Finding(
                    "table_no_header",
                    f"table {t.index}",
                    "Mark the first row as a header row that repeats.",
                )
            )
    if not doc.title:
        add(Finding("no_title", "document properties", "Give the document a title."))
    if not doc.styles.default_lang:
        add(Finding("no_language", "document settings", "Set the language of the text."))
    for i, c in enumerate(doc.controls, start=1):
        if not c.alias:
            add(
                Finding(
                    "control_no_title",
                    f"form control {i}",
                    "Give the control a title that says what to enter.",
                )
            )

    # --- warnings
    for t in doc.tables:
        if t.merged and t.rows > 1 and t.cols > 1:
            add(
                Finding(
                    "complex_table",
                    f"table {t.index}",
                    "Check that each cell still reads with the right header.",
                )
            )
        if t.nested:
            add(
                Finding(
                    "nested_table", f"table {t.index}", "Screen readers read nested tables poorly."
                )
            )
        if t.empty_rows and t.rows > 1:
            add(
                Finding(
                    "empty_table_rows",
                    f"table {t.index}",
                    f"{t.empty_rows} blank row(s); remove them or use spacing instead.",
                )
            )
    floating = [
        d
        for d in doc.drawings
        if (d.floating and d.kind not in ("vml-picture",)) or d.kind == "textbox"
    ]
    if floating:
        add(
            Finding(
                "floating_object",
                f"{len(floating)} object(s)",
                "Place them in line with text, or check where they come in reading order.",
            )
        )
    unclear = [
        lk.text
        for lk in doc.links
        if lk.text.lower().strip(" .:!") in _UNCLEAR or (_URL.match(lk.text) and len(lk.text) > 35)
    ]
    if unclear:
        add(
            Finding(
                "unclear_link",
                f"{len(unclear)} link(s), such as {_quote(unclear[0], 40)}",
                "Use words that say where the link goes.",
            )
        )
    low = _contrast(doc)
    if low:
        fg, bg, ratio, sample = low[0]
        add(
            Finding(
                "low_contrast",
                f"{len(low)} colour pair(s), such as {_quote(sample, 40)}",
                f"#{fg} on #{bg} is {ratio:.1f}:1; text needs 4.5:1 (3:1 when large).",
            )
        )
    if doc.tracked_changes:
        add(
            Finding(
                "tracked_changes",
                f"{doc.tracked_changes} change(s)",
                "Accept or reject the changes before publishing.",
            )
        )

    # --- tips
    body = [p for p in doc.paras if not p.in_table and not p.in_box]
    headings = [p for p in body if p.level is not None and p.text.strip()]
    words = sum(len(p.text.split()) for p in body)
    if not headings and words >= 250:
        add(Finding("no_headings", "whole document", "Use heading styles for section titles."))
    prev = 0
    for p in headings:
        lvl = min(p.level or 1, 9)
        if lvl > prev + 1:
            add(
                Finding(
                    "skipped_heading",
                    f"heading {_quote(p.text, 40)}",
                    f"Level {lvl} comes after level {prev or 'none'}.",
                )
            )
        prev = lvl
        if len(p.text.split()) > 20:
            add(Finding("long_heading", f"heading {_quote(p.text, 40)}", "Keep headings short."))
    for p in fake_headings(doc):
        add(Finding("fake_heading", _quote(p.text, 40), "Use a heading style for it."))
    run = 0
    blocks = 0
    for p in body:
        if not p.text.strip() and not _has_object(p):
            run += 1
            if run == 3:
                blocks += 1
        else:
            run = 0
    if blocks:
        add(
            Finding(
                "blank_lines", f"{blocks} place(s)", "Use paragraph spacing instead of empty lines."
            )
        )
    typed = 0
    for a, b in pairwise(body):
        if not a.listed and not b.listed and _BULLET.match(a.text) and _BULLET.match(b.text):
            typed += 1
    if typed:
        add(
            Finding(
                "typed_list",
                f"{typed + 1 if typed == 1 else typed} line(s)",
                "Use Word's bullets or numbering so the list is read as a list.",
            )
        )
    res.findings.sort(key=lambda f: SEVERITY_ORDER[f.severity])
    return res


def _has_object(p: Any) -> bool:
    return any(
        True
        for _ in p.el.iter(
            f"{{{NS['wp']}}}inline", f"{{{NS['wp']}}}anchor", wq("pict"), wq("object")
        )
    )


def fake_headings(doc: WordDoc) -> list[Any]:
    """Short, standalone paragraphs set in bold or a bigger size than body text, written in
    Normal style: what people type when they mean a heading."""
    body = [p for p in doc.paras if not p.in_table and not p.in_box]
    sizes = sorted(p.size for p in body if len(p.text.split()) >= 12)
    base = sizes[len(sizes) // 2] if sizes else doc.styles.default_size
    out = []
    for i, p in enumerate(body):
        text = p.text.strip()
        if p.level is not None or p.title or p.listed or not text:
            continue
        n = len(text.split())
        if n > 12 or len(text) < 3 or text[-1] in ".,;!?" or _BULLET.match(text):
            continue
        if not any(ch.isalpha() for ch in text):
            continue
        bigger = p.size >= base * 1.2
        if not (p.bold or bigger):
            continue
        nxt = next((q for q in body[i + 1 :] if q.text.strip()), None)
        if nxt is None or nxt.level is not None:
            continue
        if (nxt.bold or nxt.size >= base * 1.2) and len(nxt.text.split()) <= 12:
            continue  # a run of short bold lines: a list of labels, not a heading
        if p.bold and not bigger and len(nxt.text.split()) < 8:
            continue  # a bold label over a short line (forms, letters)
        out.append(p)
    return out


def _lum(hexcolor: str) -> float:
    r, g, b = (int(hexcolor[i : i + 2], 16) / 255 for i in (0, 2, 4))

    def ch(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast_ratio(fg: str, bg: str) -> float:
    a, b = _lum(fg), _lum(bg)
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


_HIGHLIGHT = {
    "yellow": "FFFF00",
    "green": "00FF00",
    "cyan": "00FFFF",
    "magenta": "FF00FF",
    "blue": "0000FF",
    "red": "FF0000",
    "darkBlue": "000080",
    "darkCyan": "008080",
    "darkGreen": "008000",
    "darkMagenta": "800080",
    "darkRed": "800000",
    "darkYellow": "808000",
    "darkGray": "808080",
    "lightGray": "C0C0C0",
    "black": "000000",
    "white": "FFFFFF",
}
_HEX = re.compile(r"^[0-9A-Fa-f]{6}$")


def _contrast(doc: WordDoc) -> list[tuple[str, str, float, str]]:
    seen: dict[tuple[str, str], tuple[float, str]] = {}
    for p in doc.paras:
        p_shd = p.el.find("w:pPr/w:shd", NS)
        cell = next((a for a in p.el.iterancestors() if a.tag == wq("tc")), None)
        c_shd = cell.find("w:tcPr/w:shd", NS) if cell is not None else None
        base_bg = doc.background
        for shd in (c_shd, p_shd):
            fill = (shd.get(wq("fill")) or "") if shd is not None else ""
            if _HEX.match(fill):
                base_bg = fill.upper()
        for r in p.el.iterfind(".//w:r", NS):
            text = "".join(t.text or "" for t in r.iterfind("w:t", NS)).strip()
            if not text:
                continue
            rpr = r.find("w:rPr", NS)
            if rpr is None:
                continue
            color = wval(rpr.find("w:color", NS)) or ""
            if not _HEX.match(color):
                continue
            bg = base_bg
            hl = wval(rpr.find("w:highlight", NS))
            if hl in _HIGHLIGHT:
                bg = _HIGHLIGHT[hl]
            shd = rpr.find("w:shd", NS)
            fill = (shd.get(wq("fill")) or "") if shd is not None else ""
            if _HEX.match(fill):
                bg = fill.upper()
            size = int(wval(rpr.find("w:sz", NS)) or p.size or 20)
            bold = bool(on(rpr.find("w:b", NS))) or p.bold
            large = size >= 36 or (size >= 28 and bold)
            ratio = contrast_ratio(color, bg)
            if ratio < (3.0 if large else 4.5):
                key = (color.upper(), bg)
                if key not in seen or ratio < seen[key][0]:
                    seen[key] = (ratio, text)
    return sorted(((f, b, r, t) for (f, b), (r, t) in seen.items()), key=lambda x: x[2])
