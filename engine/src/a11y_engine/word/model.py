"""What the checks and fixes need to know about a Word document: styles, headings, tables,
pictures and links, read from the XML in reading order."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from lxml import etree

from a11y_engine.word.package import NS, W, WordPackage

_W = f"{{{W}}}"
_FALLBACK = f"{{{NS['mc']}}}Fallback"
_FALSE = {"0", "false", "off", "none"}


def wq(tag: str) -> str:
    return _W + tag


def wval(el: etree._Element | None, default: str | None = None) -> str | None:
    if el is None:
        return default
    value = el.get(wq("val"))
    return default if value is None else str(value)


def on(el: etree._Element | None) -> bool | None:
    """A Word on/off property: None when absent, True unless val says off."""
    if el is None:
        return None
    return (el.get(wq("val")) or "true").lower() not in _FALSE


def in_fallback(el: etree._Element) -> bool:
    """mc:Fallback holds an older copy of a drawing (usually VML) next to the real one."""
    return any(a.tag == _FALLBACK for a in el.iterancestors())


def _int(text: str | None, default: int | None = None) -> int | None:
    try:
        return int(str(text))
    except (TypeError, ValueError):
        return default


@dataclass
class StyleInfo:
    id: str
    name: str
    based_on: str | None
    outline: int | None  # 0..8 as in Word, 9 = body text
    bold: bool | None
    size: int | None  # half-points
    numbered: bool


class Styles:
    def __init__(self, root: etree._Element | None) -> None:
        self.root = root
        self.para: dict[str, StyleInfo] = {}
        self.char: dict[str, StyleInfo] = {}
        self.default_para: str | None = None
        self.default_bold = False
        self.default_size = 20
        self.default_lang: str | None = None
        if root is None:
            return
        rpr = root.find("w:docDefaults/w:rPrDefault/w:rPr", NS)
        if rpr is not None:
            self.default_bold = bool(on(rpr.find("w:b", NS)))
            self.default_size = _int(wval(rpr.find("w:sz", NS)), 20) or 20
            lang = rpr.find("w:lang", NS)
            self.default_lang = (lang.get(wq("val")) or None) if lang is not None else None
        for st in root.iterfind("w:style", NS):
            kind = st.get(wq("type"))
            sid = st.get(wq("styleId")) or ""
            name = (wval(st.find("w:name", NS), "") or "").strip().lower()
            ppr = st.find("w:pPr", NS)
            rpr = st.find("w:rPr", NS)
            info = StyleInfo(
                sid,
                name,
                wval(st.find("w:basedOn", NS)),
                _int(wval(ppr.find("w:outlineLvl", NS))) if ppr is not None else None,
                on(rpr.find("w:b", NS)) if rpr is not None else None,
                _int(wval(rpr.find("w:sz", NS))) if rpr is not None else None,
                ppr is not None and ppr.find("w:numPr", NS) is not None,
            )
            if kind == "paragraph":
                self.para[sid] = info
                if (st.get(wq("default")) or "").lower() in ("1", "true", "on"):
                    self.default_para = sid
            elif kind == "character":
                self.char[sid] = info

    def _chain(self, sid: str | None, table: dict[str, StyleInfo]) -> Iterator[StyleInfo]:
        seen: set[str] = set()
        while sid and sid in table and sid not in seen:
            seen.add(sid)
            yield table[sid]
            sid = table[sid].based_on

    def para_style(self, p: etree._Element) -> str | None:
        return wval(p.find("w:pPr/w:pStyle", NS)) or self.default_para

    def style_name(self, sid: str | None) -> str:
        return self.para[sid].name if sid and sid in self.para else ""

    def heading_level(self, sid: str | None) -> int | None:
        """1..9 for a heading style (by name or outline level), else None."""
        for st in self._chain(sid, self.para):
            m = re.fullmatch(r"heading\s*([1-9])", st.name)
            if m:
                return int(m.group(1))
            if st.outline is not None:
                return st.outline + 1 if 0 <= st.outline <= 8 else None
        return None

    def is_title(self, sid: str | None) -> bool:
        return any(st.name == "title" for st in self._chain(sid, self.para))

    def para_bold(self, sid: str | None) -> bool:
        for st in self._chain(sid, self.para):
            if st.bold is not None:
                return st.bold
        return self.default_bold

    def para_size(self, sid: str | None) -> int:
        for st in self._chain(sid, self.para):
            if st.size:
                return st.size
        return self.default_size

    def numbered(self, sid: str | None) -> bool:
        return any(st.numbered for st in self._chain(sid, self.para))

    def char_bold(self, sid: str | None) -> bool | None:
        for st in self._chain(sid, self.char):
            if st.bold is not None:
                return st.bold
        return None

    def char_size(self, sid: str | None) -> int | None:
        for st in self._chain(sid, self.char):
            if st.size:
                return st.size
        return None


def own_text(p: etree._Element) -> str:
    """The paragraph's own words: not a text box inside it, not a Fallback copy, not field
    instructions or deleted text."""
    parts: list[str] = []
    for el in p.iter(wq("t"), wq("tab"), wq("br"), wq("cr")):
        if _owner(el) is not p:
            continue
        parts.append(el.text or "" if el.tag == wq("t") else (" " if el.tag != wq("tab") else "\t"))
    return "".join(parts)


def _owner(el: etree._Element) -> etree._Element | None:
    for a in el.iterancestors():
        if a.tag == _FALLBACK:
            return None
        if a.tag == wq("p"):
            return a
        if a.tag == wq("del"):
            return None
    return None


@dataclass
class Para:
    el: etree._Element
    index: int  # order in the body
    text: str
    style: str | None
    level: int | None  # 1..9 when a heading
    direct_level: bool  # the level comes from the paragraph itself
    title: bool
    listed: bool
    in_table: bool
    in_box: bool  # inside a text box
    bold: bool  # every run with words is bold
    size: int  # largest run size, half-points


@dataclass
class Drawing:
    el: etree._Element
    index: int  # 1-based, in reading order
    kind: str  # picture, chart, diagram, shape, textbox, group, object, vml-picture
    alt: str
    decorative: bool
    floating: bool
    image_part: str | None = None  # the picture's part inside the package
    name: str = ""
    near_text: str = ""


@dataclass
class Table:
    el: etree._Element
    index: int
    rows: int
    cols: int
    header: bool
    merged: bool
    nested: bool
    empty_rows: int
    first_row_bold: bool
    first_row_shaded: bool
    first_row_texts: list[str]
    style_first_row: bool  # the table style formats a first row and tblLook asks for it


@dataclass
class Link:
    text: str


@dataclass
class Control:
    el: etree._Element
    alias: str
    tag: str


@dataclass
class WordDoc:
    pkg: WordPackage
    styles: Styles
    paras: list[Para] = field(default_factory=list)
    drawings: list[Drawing] = field(default_factory=list)
    tables: list[Table] = field(default_factory=list)
    links: list[Link] = field(default_factory=list)
    controls: list[Control] = field(default_factory=list)
    tracked_changes: int = 0
    background: str = "FFFFFF"
    title: str = ""

    @property
    def body(self) -> etree._Element:
        root = self.pkg.xml(self.pkg.main)
        assert root is not None
        body = root.find("w:body", NS)
        assert body is not None
        return body

    def text(self, limit: int = 20000) -> str:
        out: list[str] = []
        n = 0
        for p in self.paras:
            out.append(p.text)
            n += len(p.text)
            if n > limit:
                break
        return "\n".join(out)


def _run_props(r: etree._Element, styles: Styles, p_style: str | None) -> tuple[bool, int]:
    rpr = r.find("w:rPr", NS)
    bold: bool | None = None
    size: int | None = None
    if rpr is not None:
        bold = on(rpr.find("w:b", NS))
        size = _int(wval(rpr.find("w:sz", NS)))
        rs = wval(rpr.find("w:rStyle", NS))
        if bold is None:
            bold = styles.char_bold(rs)
        if size is None:
            size = styles.char_size(rs)
    if bold is None:
        bold = styles.para_bold(p_style)
    if size is None:
        size = styles.para_size(p_style)
    return bold, size


def _para(p: etree._Element, index: int, styles: Styles) -> Para:
    sid = styles.para_style(p)
    ppr = p.find("w:pPr", NS)
    direct = _int(wval(ppr.find("w:outlineLvl", NS))) if ppr is not None else None
    if direct is not None:
        level = direct + 1 if 0 <= direct <= 8 else None
    else:
        level = styles.heading_level(sid)
    bold_all = True
    size = 0
    any_text = False
    for r in p.iter(wq("r")):
        if _owner(r) is not p:
            continue
        words = "".join(t.text or "" for t in r.iterfind("w:t", NS))
        if not words.strip():
            continue
        any_text = True
        b, s = _run_props(r, styles, sid)
        bold_all = bold_all and b
        size = max(size, s)
    anc = {a.tag for a in p.iterancestors()}
    return Para(
        el=p,
        index=index,
        text=own_text(p),
        style=sid,
        level=level,
        direct_level=direct is not None,
        title=styles.is_title(sid),
        listed=(ppr is not None and ppr.find("w:numPr", NS) is not None) or styles.numbered(sid),
        in_table=wq("tbl") in anc,
        in_box=wq("txbxContent") in anc,
        bold=any_text and bold_all,
        size=size or styles.para_size(sid),
    )


_KINDS = {
    "http://schemas.openxmlformats.org/drawingml/2006/picture": "picture",
    "http://schemas.openxmlformats.org/drawingml/2006/chart": "chart",
    "http://schemas.microsoft.com/office/drawing/2014/chartex": "chart",
    "http://schemas.openxmlformats.org/drawingml/2006/diagram": "diagram",
    "http://schemas.microsoft.com/office/word/2010/wordprocessingShape": "shape",
    "http://schemas.microsoft.com/office/word/2010/wordprocessingGroup": "group",
    "http://schemas.microsoft.com/office/word/2010/wordprocessingCanvas": "group",
    "http://schemas.microsoft.com/office/drawing/2010/main": "object",
}


def _drawing(
    d: etree._Element, index: int, doc: WordDoc, rels: dict[str, tuple[str, str, bool]]
) -> Drawing:
    pr = d.find("wp:docPr", NS)
    alt = (pr.get("descr") or "") if pr is not None else ""
    name = (pr.get("name") or "") if pr is not None else ""
    deco = False
    if pr is not None:
        for dec in pr.iter(f"{{{NS['adec']}}}decorative"):
            deco = deco or (dec.get("val") or "1").lower() in ("1", "true")
    gd = d.find("a:graphic/a:graphicData", NS)
    uri = gd.get("uri", "") if gd is not None else ""
    kind = _KINDS.get(uri, "object")
    image_part = None
    if kind == "picture" and gd is not None:
        blip = gd.find(".//a:blip", NS)
        rid = blip.get(f"{{{NS['r']}}}embed") if blip is not None else None
        if rid and rid in rels and not rels[rid][2]:
            image_part = rels[rid][1]
    if kind == "shape" and gd is not None and gd.find(".//wps:txbx", NS) is not None:
        kind = "textbox"
    return Drawing(
        d, index, kind, alt.strip(), deco, d.tag == f"{{{NS['wp']}}}anchor", image_part, name
    )


def _cell_text(tc: etree._Element) -> str:
    return " ".join(own_text(p) for p in tc.iterfind("w:p", NS)).strip()


def _shade(el: etree._Element | None) -> str | None:
    if el is None:
        return None
    fill = (el.get(wq("fill")) or "").upper()
    if fill and fill != "AUTO" and fill != "FFFFFF":
        return fill
    return None


def _table(tbl: etree._Element, index: int, doc: WordDoc) -> Table:
    rows = tbl.findall("w:tr", NS)
    cols = 0
    merged = False
    empty_rows = 0
    for tr in rows:
        n = 0
        texts = []
        for tc in tr.iterfind("w:tc", NS):
            span = _int(wval(tc.find("w:tcPr/w:gridSpan", NS)), 1) or 1
            if (
                span > 1
                or tc.find("w:tcPr/w:vMerge", NS) is not None
                or tc.find("w:tcPr/w:hMerge", NS) is not None
            ):
                merged = True
            n += span
            texts.append(_cell_text(tc))
        cols = max(cols, n)
        if texts and not any(texts):
            empty_rows += 1
    first = rows[0] if rows else None
    header = bool(first is not None and on(first.find("w:trPr/w:tblHeader", NS)))
    first_texts: list[str] = []
    bold = True
    shaded = False
    if first is not None:
        second = rows[1] if len(rows) > 1 else None
        second_shade = (
            {_shade(tc.find("w:tcPr/w:shd", NS)) for tc in second.iterfind("w:tc", NS)}
            if second is not None
            else set()
        )
        for tc in first.iterfind("w:tc", NS):
            first_texts.append(_cell_text(tc))
            sh = _shade(tc.find("w:tcPr/w:shd", NS))
            if sh and sh not in second_shade:
                shaded = True
            for p in tc.iterfind("w:p", NS):
                para = _para(p, -1, doc.styles)
                if para.text.strip() and not para.bold:
                    bold = False
        bold = bold and any(first_texts)
    look = tbl.find("w:tblPr/w:tblLook", NS)
    look_first = False
    if look is not None:
        fr = look.get(wq("firstRow"))
        if fr is not None:
            look_first = fr.lower() in ("1", "true", "on")
        else:
            try:
                look_first = bool(int(look.get(wq("val")) or "0", 16) & 0x0020)
            except ValueError:
                look_first = False
    style_first = False
    sid = wval(tbl.find("w:tblPr/w:tblStyle", NS))
    if look_first and sid and doc.styles.root is not None:
        for st in doc.styles.root.iterfind("w:style", NS):
            if st.get(wq("styleId")) == sid:
                style_first = any(
                    t.get(wq("type")) == "firstRow" for t in st.iterfind("w:tblStylePr", NS)
                )
    return Table(
        tbl,
        index,
        len(rows),
        cols,
        header,
        merged,
        any(a.tag == wq("tbl") for a in tbl.iterancestors()),
        empty_rows,
        bold,
        shaded,
        first_texts,
        style_first,
    )


def read_doc(pkg: WordPackage) -> WordDoc:
    styles = pkg.xml("word/styles.xml")
    doc = WordDoc(pkg, Styles(styles if styles is not None else _styles_part(pkg)))
    root = pkg.xml(pkg.main)
    assert root is not None
    bg = root.find("w:background", NS)
    if bg is not None and (bg.get(wq("color")) or "").upper() not in ("", "AUTO"):
        doc.background = (bg.get(wq("color")) or "FFFFFF").upper()
    body = doc.body
    rels = pkg.rels(pkg.main)
    n = 0
    for p in body.iter(wq("p")):
        if in_fallback(p):
            continue
        doc.paras.append(_para(p, n, doc.styles))
        n += 1
    k = 0
    paras_by_el = {id(p.el): p for p in doc.paras}
    for d in body.iter(f"{{{NS['wp']}}}inline", f"{{{NS['wp']}}}anchor"):
        if in_fallback(d):
            continue
        k += 1
        dr = _drawing(d, k, doc, rels)
        owner = next((a for a in d.iterancestors() if a.tag == wq("p")), None)
        if owner is not None and id(owner) in paras_by_el:
            dr.near_text = _near(doc, paras_by_el[id(owner)].index)
        doc.drawings.append(dr)
    for shape in body.iter(f"{{{NS['v']}}}shape", f"{{{NS['v']}}}rect", f"{{{NS['o']}}}OLEObject"):
        if in_fallback(shape):
            continue
        if shape.tag.endswith("OLEObject"):
            continue  # its VML shape is counted
        img = shape.find("v:imagedata", NS)
        if img is None:
            continue
        k += 1
        part = None
        rid = img.get(f"{{{NS['r']}}}id")
        if rid and rid in rels and not rels[rid][2]:
            part = rels[rid][1]
        doc.drawings.append(
            Drawing(
                shape,
                k,
                "vml-picture",
                (shape.get("alt") or "").strip(),
                False,
                "position:absolute" in (shape.get("style") or ""),
                part,
            )
        )
    for t, tbl in enumerate((t for t in body.iter(wq("tbl")) if not in_fallback(t)), start=1):
        doc.tables.append(_table(tbl, t, doc))
    for h in body.iter(wq("hyperlink")):
        if in_fallback(h):
            continue
        text = "".join(t.text or "" for t in h.iter(wq("t")))
        doc.links.append(Link(text.strip()))
    for sdt in body.iter(wq("sdt")):
        pr = sdt.find("w:sdtPr", NS)
        if (
            pr is None
            or pr.find("w:docPartObj", NS) is not None
            or pr.find("w:docPartList", NS) is not None
        ):
            continue
        form = any(
            pr.find(f"w:{k}", NS) is not None
            for k in ("text", "comboBox", "dropDownList", "date", "picture")
        ) or any(c.tag.endswith("}checkbox") for c in pr)
        if not form:
            continue
        doc.controls.append(
            Control(
                sdt,
                (wval(pr.find("w:alias", NS), "") or "").strip(),
                (wval(pr.find("w:tag", NS), "") or "").strip(),
            )
        )
    doc.tracked_changes = sum(
        1 for _ in body.iter(wq("ins"), wq("del"), wq("moveFrom"), wq("moveTo"))
    )
    core = pkg.xml("docProps/core.xml")
    if core is not None:
        el = core.find("dc:title", NS)
        doc.title = (el.text or "").strip() if el is not None else ""
    return doc


def _styles_part(pkg: WordPackage) -> etree._Element | None:
    for typ, target, external in pkg.rels(pkg.main).values():
        if typ.endswith("/styles") and not external:
            return pkg.xml(target)
    return None


def _near(doc: WordDoc, index: int, limit: int = 300) -> str:
    before = " ".join(p.text for p in doc.paras[max(0, index - 2) : index] if p.text.strip())
    after = " ".join(p.text for p in doc.paras[index + 1 : index + 3] if p.text.strip())
    return f"Before: {before[-limit:]}\nAfter: {after[:limit]}"
