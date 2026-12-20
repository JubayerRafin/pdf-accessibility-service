"""Read the fillable fields of a PDF: kind, flags, tooltip and widgets on their pages.

Only reads. The objects returned (`FieldRef`) are valid while the pikepdf file is open.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import pikepdf
from pikepdf import Array, Dictionary

from a11y_engine.forms.plan import FieldKind, FormField, FormWidget

_MAX_DEPTH = 32
_RADIO = 1 << 15
_PUSH = 1 << 16
_COMBO = 1 << 17
_REQUIRED = 1 << 1
_READONLY = 1 << 0
_HIDDEN = 1 << 1  # annotation flag
_NOVIEW = 1 << 5

# Tooltips and names that say nothing: "Text1", "Check Box 3", "f1_01[0]", "topmostSubform"
MEANINGLESS = re.compile(
    r"^(text|textfield|text ?box|text field|check ?box|checkbox|radio( ?button)?|button|"
    r"push ?button|field|combo ?box|list ?box|drop ?down|dropdown|untitled|fill|undefined|"
    r"signature|sig|date|group|choice|option|f|c|t|p|page|form|topmostsubform)"
    r"[\s_\-\.\[\]#0-9]*$",
    re.I,
)


@dataclass
class FieldRef:
    """A terminal field and its widgets, as objects of the open file."""

    field: Any  # the terminal field dictionary (may be the widget itself)
    widgets: list[tuple[int, Any]] = field(default_factory=list)  # (page index, widget)
    info: FormField | None = None


def _inherited(d: Any, key: str) -> Any:
    cur = d
    for _ in range(_MAX_DEPTH):
        if not isinstance(cur, Dictionary):
            return None
        if key in cur:
            return cur[key]
        cur = cur.get("/Parent")
    return None


def _text(v: Any) -> str:
    if v is None:
        return ""
    try:
        return " ".join(str(v).split())
    except (UnicodeDecodeError, ValueError):
        return ""


def full_name(d: Any) -> str:
    parts: list[str] = []
    cur = d
    for _ in range(_MAX_DEPTH):
        if not isinstance(cur, Dictionary):
            break
        if "/T" in cur:
            parts.append(_text(cur.T))
        cur = cur.get("/Parent")
    return ".".join(reversed([p for p in parts if p]))


def _kind(d: Any) -> FieldKind:
    ft = str(_inherited(d, "/FT") or "")
    ff = int(_inherited(d, "/Ff") or 0)
    if ft == "/Btn":
        if ff & _PUSH:
            return "push"
        return "radio" if ff & _RADIO else "check"
    if ft == "/Ch":
        return "choice" if ff & _COMBO else "list"
    if ft == "/Sig":
        return "signature"
    return "text"


def meaningful(text: str, name: str = "") -> bool:
    """A tooltip worth keeping: has letters, isn't a default name or the internal name."""
    t = " ".join(text.split())
    if sum(ch.isalpha() for ch in t) < 2:
        return False
    if MEANINGLESS.match(t):
        return False
    last = name.rsplit(".", 1)[-1] if name else ""
    return not (last and t == last and not re.search(r"\s", t) and re.search(r"[\d_\[\]]", t))


def _on_state(widget: Any) -> str:
    ap = widget.get("/AP")
    n = ap.get("/N") if isinstance(ap, Dictionary) else None
    if isinstance(n, Dictionary):
        for k in n:
            if str(k) != "/Off":
                return str(k)[1:]
    return ""


def _terminal(node: Any, out: list[Any], seen: set[tuple[int, int]], depth: int) -> None:
    if depth > _MAX_DEPTH or not isinstance(node, Dictionary):
        return
    if node.is_indirect:
        if node.objgen in seen:
            return
        seen.add(node.objgen)
    kids = node.get("/Kids")
    child_fields = []
    if isinstance(kids, Array):
        # a kid with a partial name (T) is a field; one without is a widget of this field
        child_fields = [k for k in kids if isinstance(k, Dictionary) and "/T" in k]
    if child_fields:
        for k in child_fields:
            _terminal(k, out, seen, depth + 1)
        # widgets mixed with child fields belong to this node; rare, kept with it
        assert isinstance(kids, Array)
        if any(isinstance(k, Dictionary) and "/T" not in k for k in kids):
            out.append(node)
        return
    out.append(node)


def read_fields(
    pdf: pikepdf.Pdf, origins: list[tuple[float, float]] | None = None
) -> list[FieldRef]:
    """Every terminal field with at least one widget on a page, in AcroForm order."""
    form = pdf.Root.get("/AcroForm")
    if not isinstance(form, Dictionary) or not isinstance(form.get("/Fields"), Array):
        return []
    page_of: dict[tuple[int, int], int] = {}
    for i, page in enumerate(pdf.pages):
        annots = page.obj.get("/Annots")
        if not isinstance(annots, Array):
            continue
        for a in annots:
            if isinstance(a, Dictionary) and a.is_indirect:
                page_of.setdefault(a.objgen, i)
    terms: list[Any] = []
    seen: set[tuple[int, int]] = set()
    for f in form.Fields:
        _terminal(f, terms, seen, 0)
    out: list[FieldRef] = []
    for d in terms:
        kids = d.get("/Kids")
        candidates = (
            [k for k in kids if isinstance(k, Dictionary)] if isinstance(kids, Array) else [d]
        )
        widgets = [
            (page_of[w.objgen], w)
            for w in candidates
            if w.is_indirect and w.objgen in page_of and str(w.get("/Subtype", "")) == "/Widget"
        ]
        if not widgets:
            continue
        name = full_name(d)
        kind = _kind(d)
        ff = int(_inherited(d, "/Ff") or 0)
        fws: list[FormWidget] = []
        for pi, w in widgets:
            r = [float(v) for v in w.get("/Rect", [0, 0, 0, 0])]
            ox, oy = origins[pi] if origins and pi < len(origins) else (0.0, 0.0)
            bbox = (
                min(r[0], r[2]) - ox,
                min(r[1], r[3]) - oy,
                max(r[0], r[2]) - ox,
                max(r[1], r[3]) - oy,
            )
            flags = int(w.get("/F", 0) or 0)
            fws.append(
                FormWidget(
                    page=pi,
                    bbox=bbox,
                    state=_on_state(w) if kind in ("check", "radio") else "",
                    hidden=bool(flags & (_HIDDEN | _NOVIEW)) or bbox[2] - bbox[0] <= 0,
                )
            )
        info = FormField(
            id=f"f{len(out) + 1}",
            name=name,
            kind=kind,
            widgets=fws,
            author_tu=_text(d.get("/TU")),
            required_flag=bool(ff & _REQUIRED),
            readonly=bool(ff & _READONLY),
        )
        out.append(FieldRef(d, widgets, info))
    return out


def has_xfa(pdf: pikepdf.Pdf) -> bool:
    form = pdf.Root.get("/AcroForm")
    return isinstance(form, Dictionary) and "/XFA" in form
