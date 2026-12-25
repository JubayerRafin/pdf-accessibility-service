"""Read a page's content stream twice and line the two readings up.

pikepdf gives the exact list of operators that the tag writer will copy and wrap.
pdfminer.six interprets the same stream and tells us, for each character, where it sits on
the page, its font, size and Unicode text. Both readings count the same "content items"
(text-showing, painting, XObject and inline-image operators) in the same order, so the
n-th counted operator in one is the n-th in the other. When the counts differ on a page,
the page is reported as unsupported instead of guessed at.

Text is data here: it is measured and grouped, never executed or sent anywhere.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pikepdf
from pdfminer.converter import PDFPageAggregator
from pdfminer.layout import LAParams, LTChar, LTCurve, LTFigure, LTImage, LTPage
from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
from pdfminer.pdfpage import PDFPage

logging.getLogger("pdfminer").setLevel(logging.ERROR)

TEXT_OPS = frozenset({"Tj", "TJ", "'", '"'})
PAINT_OPS = frozenset({"S", "s", "f", "F", "f*", "B", "B*", "b", "b*", "sh"})
PATH_OPS = frozenset({"m", "l", "c", "v", "y", "h", "re"})
INLINE_IMAGE = "INLINE IMAGE"
COUNTED = TEXT_OPS | PAINT_OPS | {"Do", INLINE_IMAGE}

_BOLD = re.compile(r"(bold|black|heavy|semibold|demi|,b$|-b$|bd$)", re.I)
_ITALIC = re.compile(r"(italic|oblique|,i$|-i$|it$)", re.I)


@dataclass
class Char:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    size: float
    font: str
    op: int  # counted-operator index this glyph was drawn by
    upright: bool = True

    @property
    def bold(self) -> bool:
        return bool(_BOLD.search(self.font.split("+")[-1]))

    @property
    def italic(self) -> bool:
        return bool(_ITALIC.search(self.font.split("+")[-1]))


@dataclass
class ContentOp:
    """One counted operator as pikepdf reads it, plus where it sits in the operator list."""

    index: int  # counted index (0, 1, 2, ...)
    position: int  # index in the full operator list
    kind: str  # text | path | xobject | inline_image | shading
    operator: str
    in_text_object: bool
    in_artifact: bool  # already inside /Artifact marked content in the original
    in_tagged: bool  # already inside marked content that carries an MCID
    marked_depth: int  # how many marked-content sequences are open around it
    path_start: int | None = None  # for paths: list index of the first construction operator
    xobject_subtype: str = ""
    invisible: bool = False  # text drawn with render mode 3
    # text render mode in force, with the graphics state saved and restored by q and Q
    # (2 and 6 fill and stroke the letters: Word's way of drawing bold with a regular font)
    render_mode: int = 0


@dataclass
class Visual:
    op: int
    kind: str  # image | form
    bbox: tuple[float, float, float, float]
    has_image: bool = False
    has_text: bool = False
    n_paths: int = 0


@dataclass
class PathBox:
    op: int
    bbox: tuple[float, float, float, float]


@dataclass
class PageContent:
    index: int
    width: float
    height: float
    rotate: int
    origin: tuple[float, float]  # mediabox lower-left, to map back to user space
    ops: list[ContentOp]
    chars: list[Char]
    visuals: list[Visual]
    paths: list[PathBox] = field(default_factory=list)
    supported: bool = True
    reason: str = ""
    raw_ops: list[Any] = field(default_factory=list, repr=False)


# ---------------------------------------------------------------- pikepdf side


def read_ops(page: Any) -> tuple[list[Any], list[ContentOp]]:
    """Parse the page's operators and describe every counted one.

    `page` may also be any object with an `.obj` content stream, such as a form XObject.
    """
    raw = list(pikepdf.parse_content_stream(page if isinstance(page, pikepdf.Page) else page.obj))
    out: list[ContentOp] = []
    in_bt = False
    marked: list[str] = []  # "artifact" | "tagged" | "other"
    path_start: int | None = None
    render_mode = 0
    mode = 0  # render mode with q/Q state saving (render_mode above keeps its old meaning)
    saved: list[int] = []
    xobjects = page.obj.get("/Resources", pikepdf.Dictionary()).get(
        "/XObject", pikepdf.Dictionary()
    )
    counted = 0
    for pos, item in enumerate(raw):
        if isinstance(item, pikepdf.ContentStreamInlineImage):
            op = INLINE_IMAGE
        else:
            op = str(item.operator)
        if op == "BT":
            in_bt = True
            continue
        if op == "ET":
            in_bt = False
            continue
        if op == "q":
            saved.append(mode)
            continue
        if op == "Q":
            mode = saved.pop() if saved else 0
            continue
        if op == "Tr" and item.operands:
            try:
                render_mode = int(item.operands[0])
            except (TypeError, ValueError):
                render_mode = 0
            mode = render_mode
            continue
        if op in ("BMC", "BDC"):
            tag = str(item.operands[0]) if item.operands else ""
            kind = "other"
            if tag == "/Artifact":
                kind = "artifact"
            elif op == "BDC" and len(item.operands) > 1:
                props = item.operands[1]
                if isinstance(props, pikepdf.Dictionary) and "/MCID" in props:
                    kind = "tagged"
            marked.append(kind)
            continue
        if op == "EMC":
            if marked:
                marked.pop()
            continue
        if op in PATH_OPS:
            if path_start is None:
                path_start = pos
            continue
        if op == "n":
            path_start = None
            continue
        if op not in COUNTED:
            continue
        kind = "text"
        subtype = ""
        start = None
        if op in PAINT_OPS:
            kind = "shading" if op == "sh" else "path"
            start = path_start if kind == "path" else None
            path_start = None
        elif op == "Do":
            kind = "xobject"
            name = item.operands[0] if item.operands else None
            xo = xobjects.get(str(name)) if name is not None else None
            if xo is not None:
                subtype = str(xo.get("/Subtype", ""))
        elif op == INLINE_IMAGE:
            kind = "inline_image"
        out.append(
            ContentOp(
                index=counted,
                position=pos,
                kind=kind,
                operator=op,
                in_text_object=in_bt,
                in_artifact="artifact" in marked,
                in_tagged="tagged" in marked,
                marked_depth=len(marked),
                path_start=start,
                xobject_subtype=subtype,
                invisible=kind == "text" and render_mode == 3,
                render_mode=mode if kind == "text" else 0,
            )
        )
        counted += 1
    return raw, out


# ---------------------------------------------------------------- pdfminer side


@dataclass
class _State:
    op: int = -1
    in_op: bool = False


class _Device(PDFPageAggregator):
    def __init__(self, rsrcmgr: PDFResourceManager, laparams: LAParams | None) -> None:
        super().__init__(rsrcmgr, laparams=laparams)
        self.state = _State()
        self.chars: list[Char] = []
        self.visuals: list[Visual] = []
        self.paths: list[PathBox] = []
        self._figure_ops: list[int] = []

    def paint_path(self, *args: Any, **kwargs: Any) -> None:
        before = len(self.cur_item._objs)
        super().paint_path(*args, **kwargs)
        if self._figure_ops:  # inside a form XObject: the form is one visual already
            return
        for obj in self.cur_item._objs[before:]:
            self.paths.append(PathBox(self.state.op, (obj.x0, obj.y0, obj.x1, obj.y1)))

    def render_char(self, *args: Any, **kwargs: Any) -> float:
        adv = super().render_char(*args, **kwargs)
        item = self.cur_item._objs[-1] if self.cur_item._objs else None
        if isinstance(item, LTChar):
            item.op_index = self.state.op  # type: ignore[attr-defined]
        return float(adv)

    def begin_figure(self, name: str, bbox: Any, matrix: Any) -> None:
        self._figure_ops.append(self.state.op)
        super().begin_figure(name, bbox, matrix)

    def end_figure(self, name: str) -> None:
        fig = self.cur_item
        super().end_figure(name)
        op = self._figure_ops.pop()
        if isinstance(fig, LTFigure) and not self._figure_ops:
            kids = list(fig)
            only_image = len(kids) == 1 and isinstance(kids[0], LTImage)
            self.visuals.append(
                Visual(
                    op,
                    "image" if only_image else "form",
                    (fig.x0, fig.y0, fig.x1, fig.y1),
                    has_image=_contains(fig, LTImage),
                    has_text=_contains(fig, LTChar),
                    n_paths=_count(fig, LTCurve),
                )
            )


def _count(node: Any, kind: type) -> int:
    if isinstance(node, kind):
        return 1
    try:
        return sum(_count(child, kind) for child in node)
    except TypeError:
        return 0


def _contains(node: Any, kind: type) -> bool:
    if isinstance(node, kind):
        return True
    try:
        return any(_contains(child, kind) for child in node)
    except TypeError:
        return False


def _counted(name: str) -> Callable[..., Any]:
    """Wrap an operator method so the top-level call counts once.

    pdfminer reads how many operands to pop from the method's own argument count, so each
    wrapper keeps the exact arity of the method it wraps.
    """
    base = getattr(PDFPageInterpreter, name)
    arity = base.__code__.co_argcount - 1

    def run(self: PDFPageInterpreter, args: tuple[Any, ...]) -> Any:
        st: _State = self.device.state  # type: ignore[attr-defined]
        if st.in_op:  # nested call (", ' call TJ; s calls S) or inside a form XObject
            return base(self, *args)
        st.op += 1
        st.in_op = True
        try:
            return base(self, *args)
        finally:
            st.in_op = False

    def w0(self: PDFPageInterpreter) -> Any:
        return run(self, ())

    def w1(self: PDFPageInterpreter, a: Any) -> Any:
        return run(self, (a,))

    def w3(self: PDFPageInterpreter, a: Any, b: Any, c: Any) -> Any:
        return run(self, (a, b, c))

    wrappers: dict[int, Callable[..., Any]] = {0: w0, 1: w1, 3: w3}
    wrapper = wrappers[arity]
    wrapper.__name__ = name
    return wrapper


class _Interpreter(PDFPageInterpreter):
    pass


for _name in (
    "do_Tj",
    "do_TJ",
    "do__q",
    "do__w",
    "do_S",
    "do_s",
    "do_f",
    "do_F",
    "do_f_a",
    "do_B",
    "do_B_a",
    "do_b",
    "do_b_a",
    "do_sh",
    "do_Do",
    "do_EI",
):
    setattr(_Interpreter, _name, _counted(_name))


def _collect_chars(layout: LTPage) -> list[Char]:
    out: list[Char] = []

    def walk(node: Any) -> None:
        if isinstance(node, LTChar):
            op = getattr(node, "op_index", -1)
            out.append(
                Char(
                    node.get_text(),
                    node.x0,
                    node.y0,
                    node.x1,
                    node.y1,
                    round(float(node.size), 2),
                    str(node.fontname),
                    int(op),
                    bool(getattr(node, "upright", True)),
                )
            )
            return
        try:
            for child in node:
                walk(child)
        except TypeError:
            return

    walk(layout)
    return out


def read_pages(path: Path, keep_raw: bool = True, only: int | None = None) -> list[PageContent]:
    """Read every page with both parsers. Never raises on a bad page; marks it unsupported.

    `keep_raw=False` drops pikepdf's operator list once the page is read: only the repair of
    already-tagged files rewrites operators, and holding them costs several MB a page (most of a
    200-page file's memory). `only` reads just the page with that index."""
    pages: list[PageContent] = []
    rsrc = PDFResourceManager(caching=True)
    with pikepdf.open(path) as pdf, path.open("rb") as fh:
        miner_pages = PDFPage.get_pages(fh)
        for i, (pk_page, mp) in enumerate(zip(pdf.pages, miner_pages, strict=False)):
            if only is not None and i != only:
                continue
            box = [float(v) for v in pk_page.mediabox]
            rotate = int(pk_page.obj.get("/Rotate", 0) or 0) % 360
            w, h = box[2] - box[0], box[3] - box[1]
            if rotate in (90, 270):
                w, h = h, w
            try:
                raw, ops = read_ops(pk_page)
            except Exception as exc:
                pages.append(
                    PageContent(
                        i,
                        w,
                        h,
                        rotate,
                        (box[0], box[1]),
                        [],
                        [],
                        [],
                        supported=False,
                        reason="parse",
                    )
                )
                logging.getLogger(__name__).info("page %d: %s", i, type(exc).__name__)
                continue
            device = _Device(rsrc, laparams=None)
            interp = _Interpreter(rsrc, device)
            try:
                interp.process_page(mp)
                layout = device.get_result()
            except Exception as exc:
                pages.append(
                    PageContent(
                        i,
                        w,
                        h,
                        rotate,
                        (box[0], box[1]),
                        ops,
                        [],
                        [],
                        supported=False,
                        reason="interpret",
                    )
                )
                logging.getLogger(__name__).info("page %d: %s", i, type(exc).__name__)
                continue
            seen = device.state.op + 1
            page = PageContent(
                index=i,
                width=w,
                height=h,
                rotate=rotate,
                origin=(box[0], box[1]),
                ops=ops,
                chars=_collect_chars(layout),
                visuals=device.visuals,
                paths=device.paths,
                raw_ops=raw if keep_raw else [],
            )
            if seen != len(ops):
                page.supported = False
                page.reason = f"operator count mismatch ({seen} vs {len(ops)})"
            elif any(o.in_tagged for o in ops):
                page.supported = False
                page.reason = "page already has tagged content"
            pages.append(page)
    return pages
