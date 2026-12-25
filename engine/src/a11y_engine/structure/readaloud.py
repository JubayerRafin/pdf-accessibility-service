"""What a screen reader reads, in order: the fixed file's tags as a plain list (pilot review #7).

A reviewer checks reading order fastest by reading the text the way a screen reader will: each
heading with its level, each paragraph, list item, table row and picture description, in tag
order. This reads the fixed file itself (whatever made its tags: the engine's plan, the
author's tags it repaired, or OCR), so what the reviewer sees is what the client gets.

Nothing here changes the file.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import pikepdf

from a11y_engine.structure.content import Char
from a11y_engine.structure.retag import _page_infos, _PageInfo
from a11y_engine.structure.tree import Element, read_from

# Elements read as one line each, when no element of these kinds sits inside them.
BLOCKS = frozenset(
    {"H", "H1", "H2", "H3", "H4", "H5", "H6", "P", "LI", "Caption", "TOCI", "Note", "Quote",
     "BlockQuote", "Code", "BibEntry", "Index", "Form"}
)  # fmt: skip
PICTURES = frozenset({"Figure", "Formula"})
MAX_LINES = 3000
MAX_TEXT = 300


@dataclass
class Line:
    kind: str  # the standard type: H1..H6, P, LI, TR, Figure, ...
    page: int | None  # 0-based, of the line's first marked content
    text: str
    header: bool = False  # a table row of header cells
    empty: bool = False  # a screen reader would announce the element but read no text
    depth: int = 0  # lists inside lists: 1 for an item of a nested list
    odd: bool = False  # holds characters a screen reader can't read as letters


_CID = re.compile(r"\(cid:\d+\)")
# Private-use characters (symbol-font bullets), and Word's Calibri "ti" ligature read as "Ɵ"
_ODD = re.compile(r"[\ue000-\uf8ff\ufffd]|(?<=[a-z])\u019f|\u019f(?=[a-z])")


def _clean(text: str) -> str:
    return " ".join(_CID.sub("\ufffd", text).split())


def _chars_by_mcid(info: _PageInfo) -> dict[int, list[Char]]:
    by_op: dict[int, list[Char]] = {}
    for ch in info.content.chars:
        by_op.setdefault(ch.op, []).append(ch)
    out: dict[int, list[Char]] = {}
    for op, mark in info.marks.items():
        if mark.mcid is not None and op in by_op:
            out.setdefault(mark.mcid, []).extend(by_op[op])
    return out


def _spaced(chars: list[Char]) -> str:
    """The text with the spaces a PDF often leaves out: many files only move to the next line or
    the next word, and PDF readers work out the space from where the letters are."""
    out: list[str] = []
    prev: Char | None = None
    for c in chars:
        if prev is not None and prev.text.strip() and c.text.strip():
            size = max(prev.size, c.size, 1)
            down = abs(c.y0 - prev.y0)
            next_line = down > 0.9 * size or (down > 0.5 * size and c.x0 < prev.x0)
            next_word = c.x0 - prev.x1 > 0.15 * size
            # Chinese and Japanese lines run on without a space, and so does a word cut by a hyphen
            runs_on = prev.text in "-\u2010\u00ad" or (prev.text >= "\u2e80" and c.text >= "\u2e80")
            if prev.upright and c.upright and (next_word or (next_line and not runs_on)):
                out.append(" ")
        out.append(c.text)
        prev = c
    return "".join(out)


def read_aloud(path: Path, max_lines: int = MAX_LINES) -> dict[str, Any]:
    """The tagged text of a file in reading order, as lines, and whether it was cut short."""
    infos = _page_infos(path)
    with pikepdf.open(path) as pdf:
        tree = read_from(pdf)
        index = {p.obj.objgen: i for i, p in enumerate(pdf.pages)}
        chars: dict[int, dict[int, list[Char]]] = {}

        def mc_text(el: Element) -> tuple[str, int | None]:
            found: list[Char] = []
            first: int | None = None
            for ref in el.mcrs:
                page = index.get(ref.page)
                if page is None or page >= len(infos) or ref.stream is not None:
                    continue
                if page not in chars:
                    chars[page] = _chars_by_mcid(infos[page])
                first = page if first is None else first
                found.extend(chars[page].get(ref.mcid, []))
            return _spaced(found), first

        def subtree_text(el: Element) -> tuple[str, int | None]:
            if el.actual_text:
                return el.actual_text, mc_text(el)[1]
            own, page = mc_text(el)
            parts = [own]
            for c in el.children:
                t, p = subtree_text(c)
                parts.append(t)
                page = page if page is not None else p
            return " ".join(x for x in parts if x), page

        def has_block(el: Element) -> bool:
            return any(c.std in BLOCKS or c.std in PICTURES or has_block(c) for c in el.children)

        lines: list[Line] = []
        truncated = False

        def add(line: Line) -> None:
            nonlocal truncated
            if len(lines) >= max_lines:
                truncated = True
                return
            line.text = _clean(line.text)[:MAX_TEXT]
            line.odd = bool(_ODD.search(line.text))
            lines.append(line)

        def walk(el: Element) -> None:
            if truncated:
                return
            if el.std in PICTURES:
                _, page = subtree_text(el)
                alt = _clean(el.alt or el.actual_text)
                add(Line(el.std, page, alt, empty=not alt))
                return
            if el.std == "TR":
                cells = [c for c in el.children if c.std in ("TH", "TD")]
                parts = [subtree_text(c) for c in cells]
                page = next((p for _, p in parts if p is not None), None)
                text = " | ".join(_clean(t) or "(empty)" for t, _ in parts)
                header = bool(cells) and all(c.std == "TH" for c in cells)
                add(Line("TR", page, text, header=header, empty=not cells))
                return
            if el.std in BLOCKS and not has_block(el):
                text, page = subtree_text(el)
                lists, up = 0, el.parent
                while up is not None:
                    lists += up.std == "L"
                    up = up.parent
                add(Line(el.std, page, text, empty=not _clean(text), depth=max(lists - 1, 0)))
                return
            for c in el.children:
                walk(c)

        for el in tree.elements:
            if el.parent is None:
                walk(el)
    return {"lines": [asdict(x) for x in lines], "truncated": truncated, "tagged": tree.has_root}


def read_aloud_in_child(path: str) -> dict[str, Any]:
    """`read_aloud` inside the sandbox (ADR 17)."""
    return read_aloud(Path(path))
