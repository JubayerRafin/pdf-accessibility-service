"""Fixes a Word file where the fix is safe, and says which fixes a person should check.

Nothing here changes how the pages look: headings are marked with an outline level on the
paragraph (its style and look stay), a table's first row is marked as its header row, the
title and language go into the document's properties, and picture descriptions go into the
pictures' alternative text. Fixes that rest on a guess are applied and listed for review.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from lxml import etree

from a11y_engine.pdf.language import guess_language
from a11y_engine.word.check import CheckResult, Finding, check, fake_headings, needs_alt
from a11y_engine.word.model import Para, WordDoc, read_doc, wq
from a11y_engine.word.package import NS, WordPackage

# The child elements that must come after the one being added (Word refuses files whose
# properties are out of the schema's order).
_PPR_AFTER = ("divId", "cnfStyle", "rPr", "sectPr", "pPrChange")
_RPR_AFTER = ("eastAsianLayout", "specVanish", "oMath")
_SDTPR_AFTER = (
    "tag",
    "id",
    "lock",
    "placeholder",
    "temporary",
    "showingPlcHdr",
    "dataBinding",
    "label",
    "tabIndex",
    "docPartObj",
    "docPartList",
    "text",
    "comboBox",
    "dropDownList",
    "date",
    "picture",
    "richText",
    "equation",
    "citation",
    "group",
    "bibliography",
)
DECORATIVE_EXT = "{C183D7F6-B498-43B3-948B-1728B52AA6E4}"

# A drafter takes the picture's bytes and the text around it and returns
# (alt text, decorative, low confidence), or None when it could not draft.
AltDrafter = Callable[[bytes, str], tuple[str, bool, bool] | None]


def insert_before(parent: etree._Element, child: etree._Element, later: tuple[str, ...]) -> None:
    """Put `child` before the first existing element whose local name is in `later`."""
    names = {wq(n) for n in later}
    for i, el in enumerate(parent):
        if el.tag in names:
            parent.insert(i, child)
            return
    parent.append(child)


def _sub(tag: str, **attrs: str) -> etree._Element:
    el = etree.Element(wq(tag))
    for k, v in attrs.items():
        el.set(wq(k), v)
    return el


@dataclass
class WordFixReport:
    before: CheckResult
    after: CheckResult
    title: str = ""
    title_source: str = ""
    language: str = ""
    language_source: str = ""
    headings_marked: int = 0
    headings_relevelled: int = 0
    tables_headed: int = 0
    alt_drafted: int = 0
    marked_decorative: int = 0
    controls_titled: int = 0
    notes: list[str] = field(default_factory=list)
    pictures: list[dict[str, Any]] = field(default_factory=list)
    tables: list[dict[str, Any]] = field(default_factory=list)

    def open_items(self) -> list[str]:
        return [m for f in self.before.findings if (m := f.open()) is not None]

    def fixed(self) -> list[Finding]:
        return [f for f in self.before.findings if f.fixed]

    def as_dict(self) -> dict[str, Any]:
        for n, f in enumerate(self.before.findings, start=1):
            f.id = f.id or f"w{n}"
        return {
            "before": [f.as_dict() for f in self.before.findings],
            "after": [f.as_dict() for f in self.after.findings],
            "counts_before": {s: self.before.count(s) for s in ("error", "warning", "tip")},
            "counts_after": {s: self.after.count(s) for s in ("error", "warning", "tip")},
            "title": self.title,
            "title_source": self.title_source,
            "language": self.language,
            "language_source": self.language_source,
            "headings_marked": self.headings_marked,
            "headings_relevelled": self.headings_relevelled,
            "tables_headed": self.tables_headed,
            "alt_drafted": self.alt_drafted,
            "marked_decorative": self.marked_decorative,
            "controls_titled": self.controls_titled,
            "notes": self.notes,
            "open_items": self.open_items(),
            "pictures": self.pictures,
            "tables": self.tables,
        }


def _mark(findings: list[Finding], rule: str, where: str | None, fix: str, review: bool) -> None:
    for f in findings:
        if f.rule == rule and (where is None or f.where == where or f.where.startswith(where)):
            f.fixed, f.needs_review, f.fix = True, review, fix


def _clean_name(name: str) -> str:
    stem = re.sub(r"\.(docx|dotx|docm)$", "", name, flags=re.I)
    stem = re.sub(r"[_]+", " ", stem)
    stem = re.sub(r"(?<=[a-z])-(?=[a-z])", " ", stem)
    return " ".join(stem.split())[:200]


def set_title(pkg: WordPackage, title: str) -> None:
    core = pkg.xml("docProps/core.xml")
    if core is None:
        core = etree.Element(
            f"{{{NS['cp']}}}coreProperties", nsmap={"cp": NS["cp"], "dc": NS["dc"]}
        )
        _add_core_part(pkg)
    el = core.find("dc:title", NS)
    if el is None:
        el = etree.SubElement(core, f"{{{NS['dc']}}}title")
    el.text = title
    pkg.set_xml("docProps/core.xml", core)


def _add_core_part(pkg: WordPackage) -> None:
    ct = pkg.xml("[Content_Types].xml")
    if ct is not None:
        o = etree.SubElement(ct, f"{{{NS['ct']}}}Override")
        o.set("PartName", "/docProps/core.xml")
        o.set("ContentType", "application/vnd.openxmlformats-package.core-properties+xml")
        pkg.set_xml("[Content_Types].xml", ct)
    rels = pkg.xml("_rels/.rels")
    if rels is not None:
        ids = {r.get("Id") for r in rels}
        n = 1
        while f"rIdCore{n}" in ids:
            n += 1
        r = etree.SubElement(rels, f"{{{NS['rel']}}}Relationship")
        r.set("Id", f"rIdCore{n}")
        r.set(
            "Type",
            "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties",
        )
        r.set("Target", "docProps/core.xml")
        pkg.set_xml("_rels/.rels", rels)


def set_language(doc: WordDoc, code: str) -> bool:
    styles_name = "word/styles.xml"
    root = doc.pkg.xml(styles_name)
    if root is None:
        return False
    defaults = root.find("w:docDefaults", NS)
    if defaults is None:
        defaults = _sub("docDefaults")
        root.insert(0, defaults)
    rpr_default = defaults.find("w:rPrDefault", NS)
    if rpr_default is None:
        rpr_default = _sub("rPrDefault")
        defaults.insert(0, rpr_default)
    rpr = rpr_default.find("w:rPr", NS)
    if rpr is None:
        rpr = etree.SubElement(rpr_default, wq("rPr"))
    lang = rpr.find("w:lang", NS)
    if lang is None:
        lang = _sub("lang")
        insert_before(rpr, lang, _RPR_AFTER)
    lang.set(wq("val"), code)
    doc.pkg.set_xml(styles_name, root)
    doc.styles.default_lang = code
    return True


def set_outline(p: Para, level: int) -> None:
    """Mark the paragraph as a heading of `level` (1..9) without touching its style."""
    ppr = p.el.find("w:pPr", NS)
    if ppr is None:
        ppr = _sub("pPr")
        p.el.insert(0, ppr)
    ol = ppr.find("w:outlineLvl", NS)
    if ol is None:
        ol = _sub("outlineLvl")
        insert_before(ppr, ol, _PPR_AFTER)
    ol.set(wq("val"), str(level - 1))
    p.level = level
    p.direct_level = True


def mark_header_row(tbl: etree._Element) -> None:
    tr = tbl.find("w:tr", NS)
    if tr is None:
        return
    trpr = tr.find("w:trPr", NS)
    if trpr is None:
        trpr = _sub("trPr")
        pos = 1 if len(tr) and tr[0].tag == wq("tblPrEx") else 0
        tr.insert(pos, trpr)
    hdr = trpr.find("w:tblHeader", NS)
    if hdr is None:
        hdr = etree.SubElement(trpr, wq("tblHeader"))
    if hdr.get(wq("val")) is not None:
        del hdr.attrib[wq("val")]


def set_decorative(docpr: etree._Element) -> None:
    a = NS["a"]
    ext_lst = docpr.find("a:extLst", NS)
    if ext_lst is None:
        ext_lst = etree.SubElement(docpr, f"{{{a}}}extLst")
    ext = etree.SubElement(ext_lst, f"{{{a}}}ext")
    ext.set("uri", DECORATIVE_EXT)
    dec = etree.SubElement(ext, f"{{{NS['adec']}}}decorative", nsmap={"adec": NS["adec"]})
    dec.set("val", "1")


_LABEL = re.compile(r"^[A-Za-z][A-Za-z ]{1,40}$")


def fix_word(
    pkg: WordPackage,
    file_name: str = "",
    drafter: AltDrafter | None = None,
    max_pictures: int = 40,
) -> WordFixReport:
    """Check, fix in place (in `pkg.changed`), check again. Returns what was found and done."""
    doc = read_doc(pkg)
    before = check(doc)
    report = WordFixReport(before, CheckResult())
    found = before.findings

    # Language: guessed from the text when the document sets none.
    if not doc.styles.default_lang:
        guess = guess_language(doc.text())
        if guess is not None and guess.confidence >= 0.3 and set_language(doc, guess.code):
            report.language, report.language_source = guess.code, "guessed from the text"
            _mark(
                found,
                "no_language",
                None,
                f"Language set to “{guess.code}”, guessed from the text.",
                guess.confidence < 0.8,
            )
        else:
            report.notes.append("The language could not be guessed from the text.")

    # Headings typed as bold or big text: an outline level makes them headings, look unchanged.
    fakes = fake_headings(doc)
    if fakes:
        _level_fakes(doc, fakes)
        report.headings_marked = len(fakes)
        for p in fakes:
            _mark(
                found,
                "fake_heading",
                _where_text(p.text),
                f"Marked as a level {p.level} heading (its look is unchanged).",
                True,
            )
    # Heading levels: keep the outline but close the gaps (1, 3, 4 -> 1, 2, 3).
    moved = _relevel(doc)
    report.headings_relevelled = moved
    if moved:
        _mark(
            found,
            "skipped_heading",
            None,
            "Heading levels renumbered so none is skipped (their look is unchanged).",
            True,
        )

    # Title: the Title-style paragraph, else the first top heading, else the file name.
    if not doc.title:
        title, source = "", ""
        first_title = next((p for p in doc.paras if p.title and p.text.strip()), None)
        top = next(
            (p for p in doc.paras if p.level == 1 and p.text.strip() and not p.in_table), None
        )
        if first_title is not None:
            title, source = first_title.text, "the Title paragraph"
        elif top is not None:
            title, source = top.text, "the first heading"
        elif file_name:
            title, source = _clean_name(file_name), "the file name"
        title = " ".join(title.split())[:200]
        if title:
            set_title(pkg, title)
            report.title, report.title_source = title, source
            _mark(found, "no_title", None, f"Title set to “{title}” from {source}.", True)

    # Tables: mark the first row as the header row when it looks like one.
    for t in doc.tables:
        if t.header or t.rows < 2 or t.cols < 2:
            continue
        strong = t.first_row_bold or t.first_row_shaded or t.style_first_row
        labels = [x for x in t.first_row_texts if x]
        plain = len(labels) == len(t.first_row_texts) and all(
            len(x) <= 60 and not re.fullmatch(r"[\d.,%$€£\-\s/]+", x) for x in labels
        )
        if strong or plain:
            mark_header_row(t.el)
            report.tables_headed += 1
            how = "it is set apart (bold or shaded)" if strong else "it holds short labels"
            _mark(
                found,
                "table_no_header",
                f"table {t.index}",
                f"First row marked as the header row, because {how}.",
                not strong,
            )

    # Form controls: a tag that reads as words becomes the title.
    for i, c in enumerate(doc.controls, start=1):
        if not c.alias and c.tag and _LABEL.match(c.tag):
            pr = c.el.find("w:sdtPr", NS)
            if pr is None:
                continue
            alias = _sub("alias", val=c.tag)
            insert_before(pr, alias, _SDTPR_AFTER)
            report.controls_titled += 1
            _mark(
                found,
                "control_no_title",
                f"form control {i}",
                f"Title set to “{c.tag}” from the control's tag.",
                True,
            )

    # Pictures: drafts of a description, or decorative, when a drafter is given.
    if drafter is not None:
        n = 0
        for d in doc.drawings:
            if d.alt or d.decorative or not needs_alt(d.kind) or d.kind == "vml-picture":
                continue
            if d.image_part is None or n >= max_pictures:
                continue
            data = pkg.raw.get(d.image_part)
            if not data:
                continue
            n += 1
            ans = drafter(data, d.near_text)
            if ans is None:
                continue
            alt, decorative, low = ans
            docpr = d.el.find("wp:docPr", NS)
            if docpr is None:
                continue
            where = f"picture {d.index}"
            if decorative:
                set_decorative(docpr)
                report.marked_decorative += 1
                _mark(
                    found, "missing_alt", where, "Marked as decorative (a drafted judgment).", True
                )
            elif alt:
                docpr.set("descr", alt)
                report.alt_drafted += 1
                note = " The draft is unsure." if low else ""
                _mark(found, "missing_alt", where, f"Description drafted: “{alt}”.{note}", True)

    root = pkg.xml(pkg.main)
    assert root is not None
    pkg.set_xml(pkg.main, root)
    final = read_doc(pkg)
    report.after = check(final)
    report.pictures, report.tables = pictures_of(final), tables_of(final)
    left = {(f.rule, f.where) for f in report.after.findings}
    for f in found:
        if not f.fixed and (f.rule, f.where) not in left:
            f.fixed, f.fix = True, "Resolved by the other fixes."
    return report


def _where_text(text: str) -> str:
    t = " ".join(text.split())
    return f"“{t[:40]}…”" if len(t) > 40 else f"“{t}”"


def _level_fakes(doc: WordDoc, fakes: list[Para]) -> None:
    body = [p for p in doc.paras if not p.in_table and not p.in_box]
    fake_ids = {id(p) for p in fakes}
    real = [p for p in body if p.level is not None and id(p) not in fake_ids]
    sizes = sorted({p.size for p in fakes}, reverse=True)
    if not real:
        for p in fakes:
            set_outline(p, min(sizes.index(p.size) + 1, 3))
        return
    prev: Para | None = None
    for p in body:
        if id(p) in fake_ids:
            if prev is None or prev.level is None:
                level = 1 if not real or real[0].index > p.index else 2
            elif p.size < prev.size or (p.size == prev.size and prev.bold and not p.bold):
                level = min(prev.level + 1, 6)
            else:
                level = prev.level
            set_outline(p, level)
            prev = p
        elif p.level is not None and p.text.strip():
            prev = p


def _relevel(doc: WordDoc) -> int:
    stack: list[tuple[int, int]] = []  # (original level, new level)
    moved = 0
    for p in doc.paras:
        if p.level is None or p.in_table or p.in_box or not p.text.strip():
            continue
        orig = p.level
        while stack and stack[-1][0] >= orig:
            stack.pop()
        new = stack[-1][1] + 1 if stack else 1
        stack.append((orig, new))
        if new != orig:
            set_outline(p, new)
            moved += 1
    return moved


def now() -> str:
    return datetime.now(UTC).isoformat()


def pictures_of(doc: WordDoc) -> list[dict[str, Any]]:
    """The pictures and objects the console lists, with their descriptions, in order."""
    pkg = doc.pkg
    return [
        {
            "index": d.index,
            "kind": d.kind,
            "alt": d.alt,
            "decorative": d.decorative,
            "needs_alt": needs_alt(d.kind),
            "image_part": d.image_part if d.image_part and d.image_part in pkg.raw else None,
            "near_text": d.near_text[:400],
        }
        for d in doc.drawings
    ]


def tables_of(doc: WordDoc) -> list[dict[str, Any]]:
    return [
        {
            "index": t.index,
            "rows": t.rows,
            "cols": t.cols,
            "header": t.header,
            "first_row": [x[:60] for x in t.first_row_texts[:8]],
        }
        for t in doc.tables
    ]
