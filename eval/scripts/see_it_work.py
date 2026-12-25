"""Make the files behind the website's "See it work" page.

The page plays what a screen reader has to work with in a real public PDF, before and after the
fix, with no engine behind it: everything it needs is made here once and saved in
apps/web/public/see-it-work and apps/web/src/content/see-it-work.json.

For each file in FILES:
  1. fix     run the engine on the original, then write it again with the corrections listed in
             CORRECTIONS (the same edits a reviewer makes in the console, plus the two list repairs
             the console can't make yet),
  2. measure veraPDF (PDF/UA-1), the site's own checker, tags and a pixel comparison, both versions,
  3. read    turn the file's own tags into spoken lines by the fixed rules in `spoken_lines`,
  4. speak   read those lines with a synthetic voice, one audio file per version, and note when each
             line starts, so the page can mark it.

Nothing spoken is written by hand: the words come from the PDF and the announcements from its tags.

Usage, from the repository root:
    engine/.venv/bin/python eval/scripts/see_it_work.py build --verapdf eval/.cache/verapdf/verapdf
    TTS_PYTHON eval/scripts/see_it_work_voice.py --model model.onnx --voice af_heart.bin
The voice is Kokoro-82M (Apache-2.0); see docs/see-it-work.md.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pikepdf
import pypdfium2 as pdfium
from pikepdf import Array, Dictionary, Name
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from showcase import checker, page_diff, verapdf

from a11y_engine.config import get_settings
from a11y_engine.pipeline import JobContext, run_pipeline
from a11y_engine.review import rewrite
from a11y_engine.structure.plan import Block, StructurePlan
from a11y_engine.structure.retag import _boxes_by_mcid, _page_infos, _page_text_by_mcid

ROOT = Path(__file__).resolve().parents[2]
BEFORE = ROOT / "docs" / "showcase" / "before"
PUBLIC = ROOT / "apps" / "web" / "public" / "see-it-work"
CONTENT = ROOT / "apps" / "web" / "src" / "content" / "see-it-work.json"

FILES = {
    "agenda-december-2026": "CDTF-agenda-December-3-2026.pdf",
    "agenda-march-2024": "Agenda-03-19-2024.pdf",
    "report-excerpt": "Excerpt-DataGovernance.pdf",
}

# What was corrected after the automatic fix, in words for the page. `correct` makes the edits.
CORRECTIONS = {
    "agenda-december-2026": [
        "The date and time became plain text. The engine had made them a second main heading.",
        "“Legislative Branch Organizations” and “Cross-Organizational Working Groups and "
        "Initiatives” became headings of their own. The engine had left each one inside the "
        "paragraph below it.",
        "The document title now says what the file is and its date.",
    ],
    "agenda-march-2024": [
        "“Congressional Data Task Force” and “Agenda” became headings. The engine found none.",
        "Items a to e became lists inside items 4 and 5. The engine had made one flat list.",
        "The document title now says what the file is and its date.",
    ],
    "report-excerpt": [
        "The title at the top became the main heading, and the section heading moved one level "
        "below it. The engine had made the section the main heading.",
        "A list item cut in two by the page break is one item again.",
    ],
}

RENDER_WIDTH = 900  # page picture, CSS width up to 450
HEADING = re.compile(r"^H([1-6])$")


# ------------------------------------------------------------------------------------- fixing


def _settings() -> Any:
    """The engine's settings, with its work folders inside eval/.cache."""
    folder = ROOT / "eval" / ".cache" / "see-it-work" / "work"
    folder.mkdir(parents=True, exist_ok=True)
    return get_settings().model_copy(update={"data_dir": folder})


def engine_plan(src: Path, work: Path) -> tuple[Path, StructurePlan | None]:
    """Run the engine; its output and, for a file without tags, its structure plan."""
    work.mkdir(parents=True, exist_ok=True)
    ctx = JobContext("demo", src.name, src, work, _settings())
    results = run_pipeline(ctx)
    bad = [r.stage for r in results if r.status.value == "failed"]
    if bad:
        raise SystemExit(f"{src.name}: failed at {bad}")
    plan = ctx.facts.get("plan")
    return Path(ctx.facts["output_path"]), plan if isinstance(plan, StructurePlan) else None


def _find(plan: StructurePlan, start: str) -> Block:
    hits = [b for b in plan.blocks() if b.text.startswith(start)]
    if len(hits) != 1:
        raise SystemExit(f"expected one block starting {start!r}, found {len(hits)}")
    return hits[0]


def _heading(b: Block, level: int) -> None:
    b.role, b.level = "heading", level


def _split_heading(plan: StructurePlan, b: Block, last_op: int) -> None:
    """The block's first line becomes a heading; the rest stays the paragraph."""
    page = next(p for p in plan.pages if b in p.blocks)
    mid = (b.bbox[1] + b.bbox[3]) / 2
    head = b.model_copy(deep=True)
    head.id, head.ops = b.id + "h", [o for o in b.ops if o <= last_op]
    head.bbox = (b.bbox[0], mid, b.bbox[2], b.bbox[3])
    _heading(head, 2)
    b.ops = [o for o in b.ops if o > last_op]
    b.bbox = (b.bbox[0], b.bbox[1], b.bbox[2], mid)
    page.blocks.insert(page.blocks.index(b), head)
    page.order.insert(page.order.index(b.id), head.id)


def _last_op_of_first_line(src: Path, b: Block) -> int:
    chars = _page_infos(src)[0].content.chars
    top = max(c.y1 for c in chars if c.op in b.ops)
    return max(c.op for c in chars if c.op in b.ops and c.y1 > top - 3)


def correct(slug: str, src: Path, auto: Path, plan: StructurePlan | None, out: Path) -> None:
    if slug == "report-excerpt":
        shutil.copyfile(auto, out)
        _correct_excerpt(out)
        return
    assert plan is not None
    plan = plan.model_copy(deep=True)
    if slug == "agenda-december-2026":
        date = _find(plan, "THURSDAY")
        date.role, date.level = "paragraph", None
        for b in [x for x in plan.blocks() if x.role == "paragraph" and x is not date][:2]:
            _split_heading(plan, b, _last_op_of_first_line(src, b))
        plan.title = "Congressional Data Task Force public meeting agenda, December 3, 2026"
    else:
        _heading(_find(plan, "Congressional Data Task Force"), 1)
        _heading(_find(plan, "Agenda"), 2)
        plan.title = "Congressional Data Task Force agenda, March 19, 2024"
    for b in plan.blocks():
        b.confirmed = True
    results, path, work = rewrite(src, src.name, plan, _settings())
    if path is None:
        raise SystemExit(f"{slug}: {[r.stage for r in results if r.status.value == 'failed']}")
    shutil.copyfile(path, out)
    shutil.rmtree(work, ignore_errors=True)
    if slug == "agenda-march-2024":
        _nest_lettered_items(out)


def _kids(o: Any) -> list[Any]:
    k = o.get("/K")
    return [] if k is None else list(k) if isinstance(k, Array) else [k]


def _walk(o: Any) -> Any:
    yield o
    for k in _kids(o):
        if isinstance(k, Dictionary) and "/S" in k:
            yield from _walk(k)


def _of(root: Any, kind: str) -> list[Any]:
    return [e for e in _walk(root) if str(e.S) == kind]


def _document(pdf: pikepdf.Pdf) -> Any:
    k = pdf.Root.StructTreeRoot.K
    return k[0] if isinstance(k, Array) else k


def _nest_lettered_items(path: Path) -> None:
    """Items a to e move into a list inside the numbered item above them."""
    infos = _page_infos(path)
    texts = _page_text_by_mcid(infos[0])
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        (outer,) = _of(_document(pdf), "/L")
        keep: list[Any] = []
        inner: Any = None
        for li in _kids(outer):
            body = _of(li, "/LBody")[0]
            text = "".join(texts.get(int(k), "") for k in _kids(body) if isinstance(k, int))
            if re.match(r"\s*[a-z]\.", text):
                if inner is None:
                    parent = _of(keep[-1], "/LBody")[0]
                    inner = pdf.make_indirect(
                        Dictionary(Type=Name.StructElem, S=Name.L, P=parent, K=Array([]))
                    )
                    parent.K = Array([*_kids(parent), inner])
                li.P = inner
                inner.K.append(li)
            else:
                inner = None
                keep.append(li)
        outer.K = Array(keep)
        pdf.save(path)


def _correct_excerpt(path: Path) -> None:
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        doc = _document(pdf)
        _of(doc, "/H1")[0].S = Name.H2
        _of(doc, "/P")[0].S = Name.H1
        first, second = _kids(doc)[:2]  # one section a page
        body = _of(first, "/LBody")[-1]
        inner = body.P.P
        rest = _of(second, "/LI")
        page = pdf.pages[1].obj
        moved = _kids(_of(rest[0], "/LBody")[0])
        body.K = Array(
            [*_kids(body), *(Dictionary(Type=Name.MCR, Pg=page, MCID=int(m)) for m in moved)]
        )
        owners = _parents_of(pdf, int(page.StructParents))
        for m in moved:
            owners[int(m)] = body
        for li in rest[1:]:
            li.P = inner
            inner.K.append(li)
        doc.K = Array([first, *_kids(doc)[2:]])
        pdf.save(path)


def _parents_of(pdf: pikepdf.Pdf, key: int) -> Any:
    """The parent tree's array for one page."""

    def look(node: Any) -> Any:
        nums = node.get("/Nums")
        if nums is not None:
            for i in range(0, len(nums), 2):
                if int(nums[i]) == key:
                    return nums[i + 1]
        for k in node.get("/Kids", []):
            hit = look(k)
            if hit is not None:
                return hit
        return None

    found = look(pdf.Root.StructTreeRoot.ParentTree)
    if found is None:
        raise SystemExit("page has no entry in the parent tree")
    return found


# ------------------------------------------------------------------------------------ reading


@dataclass
class Line:
    """One thing a screen reader stops at: what it announces, then the words in the file."""

    parts: list[dict[str, str]] = field(default_factory=list)  # {"say": ...} or {"text": ...}
    boxes: list[tuple[float, float, float, float]] = field(default_factory=list)
    elsewhere: bool = False  # some of its words are on another page

    def say(self, words: str) -> None:
        self.parts.append({"say": words})

    def text(self, words: str) -> None:
        if self.parts and "text" in self.parts[-1]:
            self.parts[-1]["text"] += words
        else:
            self.parts.append({"text": words})


# Marks that carry no word and no standard name: a symbol font's bullet in the private-use area.
# Screen readers pass over them, so the speech does too.
_SILENT = re.compile(r"[\ue000-\uf8ff]")


def _clean(line: Line) -> Line:
    parts = []
    for p in line.parts:
        if "text" in p:
            t = unicodedata.normalize("NFKC", _SILENT.sub("", p["text"]))
            t = " ".join(t.split())
            if t:
                parts.append({"text": t})
        else:
            parts.append(p)
    line.parts = parts
    return line


def opening(path: Path, name: str) -> Line:
    """What a viewer calls the document: its title if the file asks for that, else the file name."""
    with pikepdf.open(path) as pdf:
        prefs = pdf.Root.get("/ViewerPreferences", {})
        title = str(pdf.docinfo.get("/Title", "")).strip()
        shown = bool(prefs.get("/DisplayDocTitle", False)) and title
    line = Line()
    line.say("Title" if shown else "File name")
    line.text(title if shown else name)
    return line


def spoken_lines(path: Path, name: str) -> list[Line]:
    """Page 1 as a screen reader meets it, by these rules:

    - tagged file: the tags in order. Headings give their level, lists their number of items,
      links and pictures their kind; an empty paragraph or heading is "blank"
    - file without tags: the lines of text, in the order Chrome's PDF reader (PDFium) gives them,
      with nothing announced, because the file says nothing about what the lines are
    """
    with pikepdf.open(path) as pdf:
        tagged = "/StructTreeRoot" in pdf.Root
    body = _tagged_lines(path) if tagged else _plain_lines(path)
    return [_clean(x) for x in [opening(path, name), *body]]


def _plain_lines(path: Path) -> list[Line]:
    pdf = pdfium.PdfDocument(path)
    page = pdf[0].get_textpage()
    out, line = [], Line()
    for i in range(page.count_chars()):
        ch = page.get_text_range(i, 1)
        if ch in ("\r", "\n", "\r\n"):
            if any(p["text"].strip() for p in line.parts):
                out.append(line)
            line = Line()
            continue
        line.text(ch)
        if ch.strip():
            line.boxes.append(page.get_charbox(i, loose=True))
    if any(p["text"].strip() for p in line.parts):
        out.append(line)
    return out


def _tagged_lines(path: Path) -> list[Line]:
    info = _page_infos(path)[0]
    texts, boxes = _page_text_by_mcid(info), _boxes_by_mcid(info)
    out: list[Line] = []
    with pikepdf.open(path) as pdf:
        first = pdf.pages[0].obj.objgen
        roles = pdf.Root.StructTreeRoot.get("/RoleMap", {})

        def kind(el: Any) -> str:
            s = el.S
            for _ in range(10):
                if s not in roles:
                    break
                s = roles[s]
            return str(s)[1:]

        def leaf(o: Any, page: Any) -> tuple[int, bool] | None:
            """The kid's marked content id and whether it is on page 1; None for other kids."""
            if isinstance(o, int):
                return int(o), page == first
            if isinstance(o, Dictionary) and "/S" not in o and "/MCID" in o:
                return int(o.MCID), (o.Pg.objgen if "/Pg" in o else page) == first
            return None

        def visit(el: Any, line: Line | None, page: Any, lead: list[str]) -> None:
            """`lead` holds announcements waiting for the next line that starts."""
            k = kind(el)
            page = el.Pg.objgen if "/Pg" in el else page
            if k in ("P", "Note", "Caption", "LI", "Figure") or HEADING.match(k):
                nested = line is not None and k == "P" and not line.parts  # a P inside an LI
                if not nested:
                    line = Line()
                    for words in lead:
                        line.say(words)
                    lead.clear()
                    if m := HEADING.match(k):
                        line.say(f"Heading level {m[1]}")
                    out.append(line)
                if k == "Figure":
                    line.say("Graphic")
                    line.text(str(el.get("/Alt", "")))
                    return
            if k == "L":
                n = sum(kind(c) == "LI" for c in _kids(el) if isinstance(c, Dictionary))
                if n:
                    lead.append(f"List with {n} item{'s' if n != 1 else ''}")
                line = None
            if k == "Link" and line is not None:
                line.say("Link")
            for c in _kids(el):
                m = leaf(c, page)
                if m is not None and line is not None and m[1]:
                    line.text(texts.get(m[0], ""))
                    line.boxes.extend(boxes.get(m[0], []))
                elif m is not None and line is not None:
                    line.elsewhere = True
                elif isinstance(c, Dictionary) and "/S" in c:
                    visit(c, line, page, lead)
            if k == "Link" and line is not None:
                line.parts.append({"end": ""})  # words after the link are a part of their own

        visit(_document(pdf), None, None, [])
        on_page = [x for x in out if x.boxes or not x.elsewhere]
        for x in on_page:
            x.parts = [p for p in x.parts if "end" not in p]
            if not any("text" in p and p["text"].strip() for p in x.parts):
                x.say("Blank")
        return on_page


# ------------------------------------------------------------------------------------ measuring


def tags(path: Path) -> dict[str, Any]:
    with pikepdf.open(path) as pdf:
        out: dict[str, Any] = {
            "tagged": "/StructTreeRoot" in pdf.Root,
            "language": str(pdf.Root.get("/Lang", "")),
            "headings": 0,
            "lists": 0,
        }
        if not out["tagged"]:
            return out
        infos = _page_infos(path)
        texts = [_page_text_by_mcid(i) for i in infos]
        page_of = {p.obj.objgen: n for n, p in enumerate(pdf.pages)}

        def words(el: Any, page: Any) -> str:
            page = page_of.get(el.Pg.objgen) if "/Pg" in el else page
            t = ""
            for c in _kids(el):
                if isinstance(c, int):
                    t += texts[page].get(int(c), "")
                elif "/S" in c:
                    t += words(c, page)
                elif "/MCID" in c:
                    t += texts[page_of[c.Pg.objgen] if "/Pg" in c else page].get(int(c.MCID), "")
            return t

        for el in _walk(_document(pdf)):
            if HEADING.match(str(el.S)[1:]) and words(el, None).strip():
                out["headings"] += 1
            has_items = any(isinstance(c, Dictionary) and c.get("/S") == "/LI" for c in _kids(el))
            out["lists"] += str(el.S) == "/L" and has_items
        return out


def region(boxes: list[tuple[float, float, float, float]], w: float, h: float) -> list[float]:
    """Where a line is on the page picture, in percent: left, top, width, height."""
    if not boxes:
        return []
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
    return [round(100 * v, 2) for v in (x0 / w, (h - y1) / h, (x1 - x0) / w, (y1 - y0) / h)]


def build(verapdf_cmd: str) -> None:
    sources = json.loads((ROOT / "docs" / "showcase" / "sources.json").read_text())
    by_name = {s["file"]: s for s in sources["files"]}
    work = ROOT / "eval" / ".cache" / "see-it-work"
    shutil.rmtree(work, ignore_errors=True)
    files = []
    for slug, name in FILES.items():
        src, folder = BEFORE / name, PUBLIC / slug
        folder.mkdir(parents=True, exist_ok=True)
        before, after = folder / name, folder / name.replace(".pdf", "-fixed.pdf")
        shutil.copyfile(src, before)
        auto, plan = engine_plan(src, work / slug)
        correct(slug, src, auto, plan, after)

        both = [before, after]
        vera, score = verapdf(verapdf_cmd, both), checker(both)
        pixels = page_diff(before, after)
        pdf = pdfium.PdfDocument(before)
        w, h = pdf[0].get_size()
        picture = pdf[0].render(scale=RENDER_WIDTH / w).to_pil().convert("RGB")
        picture.quantize(48, dither=Image.Dither.NONE).save(folder / "page.webp", quality=80)

        def side(p: Path, vera: Any = vera, score: Any = score, w: float = w, h: float = h) -> Any:
            lines = spoken_lines(p, p.name)
            return {
                "pdf": f"/see-it-work/{p.parent.name}/{p.name}",
                "kb": round(p.stat().st_size / 1024),
                "score": score[p.name]["score"],
                "failedRules": vera[p.name]["failed_rules"],
                **tags(p),
                "lines": [{"parts": x.parts, "box": region(x.boxes, w, h)} for x in lines],
            }

        files.append(
            {
                "slug": slug,
                "source": by_name[name]["url"],
                "publisher": by_name[name]["publisher"],
                "pages": len(pdf),
                "picture": {
                    "src": f"/see-it-work/{slug}/page.webp",
                    "width": picture.width,
                    "height": picture.height,
                },
                "pixelsChanged": max(pixels),
                "corrections": CORRECTIONS[slug],
                "before": side(before),
                "after": side(after),
            }
        )
    CONTENT.write_text(json.dumps({"files": files}, indent=1, ensure_ascii=False) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["build"])
    ap.add_argument("--verapdf", required=True)
    args = ap.parse_args()
    cmd = str((ROOT / args.verapdf).resolve())
    os.environ["A11Y_VERAPDF_CMD"] = cmd  # the engine checks its own output with it
    build(cmd)
    for f in json.loads(CONTENT.read_text())["files"]:
        print(f["slug"], "pixels changed:", f["pixelsChanged"])
        for s in ("before", "after"):
            v = f[s]
            print(
                f"  {s}: score {v['score']}, veraPDF rules failed {v['failedRules']}, "
                f"headings {v['headings']}, lists {v['lists']}, lang {v['language'] or '-'}"
            )
            for x in v["lines"]:
                print(
                    "    ",
                    " ".join(f"[{p['say']}]" if "say" in p else p["text"][:90] for p in x["parts"]),
                )
    return 0


if __name__ == "__main__":
    sys.exit(main())
