"""Evaluate the engine on scanned PDFs: OCR accuracy, veraPDF, zero visual change, time, memory.

Four sets, each reported on its own, never as one blended score:
- document scans, English: the 24 synthetic Word-style documents and the 4 public US government
  PDFs of docs/showcase, turned into scans here;
- document scans, Spanish: our 8 Spanish documents (eval/datasets/scans/spanish), turned into
  scans here;
- real scans, English forms (FUNSD test, 50 pages) and real scans, Spanish forms (XFUND es
  validation, 50 pages): pages scanned by people, with words and boxes typed by people. Both
  are downloaded from Hugging Face at a pinned revision, used here only to measure, and never
  committed or shipped.
A fifth small set turns 6 document scans by 90, 180 and 270 degrees, to check that sideways
and upside-down pages are read.

"Turned into scans": each page is rendered and degraded the way an office scanner, a fax or a
phone does, in one of three profiles (300 dpi grey JPEG with a slight tilt and noise; 200 dpi
black and white, CCITT G4, with speckle; 150 dpi blurred JPEG), chosen in turn. The source
text, with its positions moved the same way, is the answer key.

Every file goes through the engine without Claude (intake, baseline, text layer, layout,
judgment, structure, settings, validate) with veraPDF. Then the text layer is read back from
the fixed PDF and scored against the answer key, word by word, by position:
  CER        = (characters wrong or missing + characters read where no word is) / characters
  word acc   = words read exactly (case and accents count)
  missed     = words with no character read at all
  accent acc = words with an accent, ñ, ¿ or ¡ read exactly

    engine/.venv/bin/python eval/scripts/ocr_eval.py --verapdf eval/.cache/verapdf/verapdf
"""

from __future__ import annotations

import argparse
import io
import json
import math
import multiprocessing
import random
import resource
import shutil
import statistics
import sys
import tempfile
import time
import unicodedata
import urllib.request
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from dataset import ROOT  # noqa: E402

SCANS = ROOT / "eval" / "datasets" / "scans"
GEN = SCANS / "generated"
REAL = SCANS / "real"
SYNTH = ROOT / "eval" / "datasets" / "synthetic"
SHOWCASE = ROOT / "docs" / "showcase" / "before"
SPANISH = SCANS / "spanish"
OUT = ROOT / "eval" / "results" / "ocr.json"
PROFILES = ("office300", "fax200", "low150")
REAL_SOURCES = {
    # (dataset, pinned revision of its Parquet export, file, id prefix to keep)
    "funsd": (
        "nielsr/funsd",
        "13d1972de9123f44c7c39ce6f406f7b4a25c9836",
        "default/test/0000.parquet",
        "",
    ),
    "xfund": (
        "nnul/xfund-multilingual",
        "56afb62fd1c8af3827751b6984bbb000c94628b7",
        "default/val/0000.parquet",
        "es_",
    ),
}


# --------------------------------------------------------------------------- the sets


def _words_of(path: Path) -> list[tuple[float, float, list[dict]]]:
    """Per page: width, height and the words with boxes (points, top-left origin)."""
    from pdfminer.high_level import extract_pages
    from pdfminer.layout import LAParams, LTChar, LTTextLine

    pages = []
    for lp in extract_pages(str(path), laparams=LAParams()):
        h = lp.height
        words: list[dict] = []

        def walk(node: object) -> None:
            if isinstance(node, LTTextLine):
                cur: list[LTChar] = []
                for c in [*node, None]:
                    if c is None or not isinstance(c, LTChar) or not c.get_text().strip():
                        if cur:
                            words.append(
                                {
                                    "text": "".join(x.get_text() for x in cur),
                                    "box": [
                                        min(x.x0 for x in cur),
                                        h - max(x.y1 for x in cur),
                                        max(x.x1 for x in cur),
                                        h - min(x.y0 for x in cur),
                                    ],
                                }
                            )
                        cur = []
                    else:
                        cur.append(c)
                return
            try:
                for child in node:  # type: ignore[attr-defined]
                    walk(child)
            except TypeError:
                pass

        walk(lp)
        pages.append((lp.width, lp.height, words))
    return pages


def _turn_box(b: list[float], angle: float, cx: float, cy: float) -> list[float]:
    """Box after PIL's Image.rotate(angle) about the centre (y axis pointing down)."""
    a = math.radians(angle)
    pts = []
    for x, y in ((b[0], b[1]), (b[2], b[1]), (b[0], b[3]), (b[2], b[3])):
        dx, dy = x - cx, y - cy
        pts.append(
            (cx + dx * math.cos(a) + dy * math.sin(a), cy - dx * math.sin(a) + dy * math.cos(a))
        )
    xs, ys = zip(*pts, strict=True)
    return [min(xs), min(ys), max(xs), max(ys)]


def _degrade(img, profile: str, rnd: random.Random):  # noqa: ANN001, ANN202 - PIL images
    from PIL import Image, ImageFilter

    rng = np.random.default_rng(rnd.randint(0, 2**31))
    angle = rnd.uniform(-1, 1) * {"office300": 1.0, "fax200": 0.7, "low150": 0.5}[profile]
    img = img.rotate(angle, resample=Image.BICUBIC, fillcolor=255)
    arr = np.asarray(img).astype(np.float32)
    if profile == "office300":
        arr = arr * 0.92 + 12 + rng.normal(0, 6, arr.shape)
    elif profile == "fax200":
        arr = np.where(arr + rng.normal(0, 20, arr.shape) < 150, 0, 255).astype(np.float32)
        speck = rng.random(arr.shape) < 0.0015
        arr[speck] = 255 - arr[speck]
    else:
        arr = arr * 0.9 + 15 + rng.normal(0, 4, arr.shape)
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    if profile == "low150":
        img = img.filter(ImageFilter.GaussianBlur(0.6))
    buf = io.BytesIO()
    if profile == "fax200":
        img.convert("1").save(buf, "TIFF", compression="group4")
    else:
        img.save(buf, "JPEG", quality=80 if profile == "office300" else 60)
    return Image.open(io.BytesIO(buf.getvalue())), angle


def make_document_scans() -> list[dict]:
    """Scan every source document (all its pages) into GEN; return the file list."""
    import pypdfium2 as pdfium

    GEN.mkdir(parents=True, exist_ok=True)
    sources = (
        [("synthetic", p, "en") for p in sorted(SYNTH.glob("*.pdf"))]
        + [("showcase", p, "en") for p in sorted(SHOWCASE.glob("*.pdf"))]
        + [("spanish", p, "es") for p in sorted(SPANISH.glob("*.pdf"))]
    )
    items = []
    for n, (origin, src, lang) in enumerate(sources):
        profile = PROFILES[n % 3]
        dpi = {"office300": 300, "fax200": 200, "low150": 150}[profile]
        out = GEN / f"{src.stem}.pdf"
        key = GEN / f"{src.stem}.json"
        if not (out.exists() and key.exists()):
            doc = pdfium.PdfDocument(str(src))
            images, pages = [], []
            for i, (w, h, words) in enumerate(_words_of(src)):
                rnd = random.Random(f"{src.name}-{i}")
                img = doc[i].render(scale=dpi / 72, grayscale=True).to_pil().convert("L")
                img, angle = _degrade(img, profile, rnd)
                images.append(img)
                pages.append(
                    {
                        "size": [w, h],
                        "angle": round(angle, 3),
                        "words": [x["text"] for x in words],
                        "boxes": [_turn_box(x["box"], angle, w / 2, h / 2) for x in words],
                    }
                )
            buf = io.BytesIO()
            images[0].save(buf, "PDF", resolution=dpi, save_all=True, append_images=images[1:])
            out.write_bytes(buf.getvalue())
            key.write_text(
                json.dumps(
                    {"lang": lang, "profile": profile, "source": origin, "pages": pages},
                    ensure_ascii=False,
                )
            )
        items.append(
            {
                "id": src.stem,
                "path": str(out),
                "key": str(key),
                "set": f"document scans, {'Spanish' if lang == 'es' else 'English'}",
                "origin": origin,
                "profile": profile,
            }
        )
    return items


def make_turned_scans(docs: list[dict]) -> list[dict]:
    """First page of six document scans, turned by 90, 180 and 270 degrees."""
    import pypdfium2 as pdfium

    picks = [d for d in docs if d["origin"] == "synthetic"][:4] + [
        d for d in docs if d["origin"] == "spanish"
    ][:2]
    items = []
    for n, d in enumerate(picks):
        deg = (90, 180, 270)[n % 3]
        out = GEN / f"turned{deg}-{d['id']}.pdf"
        if not out.exists():
            page = pdfium.PdfDocument(d["path"])[0]
            img = page.render(scale=200 / 72, grayscale=True).to_pil().convert("L")
            img.rotate(deg, expand=True).save(out, "PDF", resolution=200)
        items.append(
            {
                "id": out.stem,
                "path": str(out),
                "key": d["key"],
                "set": "turned pages",
                "turn": deg,
                "origin": d["origin"],
            }
        )
    return items


def make_layered_scans(docs: list[dict]) -> list[dict]:
    """Six documents scanned by a tool that adds its own hidden text layer (Tesseract's PDF
    output, as OCRmyPDF and many scanners make): the engine must keep that layer and tag it."""
    import pypdfium2 as pdfium
    import tesserocr

    from a11y_engine.ocr.engines import models_dir

    picks = [d for d in docs if d["origin"] == "synthetic" and d["profile"] == "office300"][:6]
    items = []
    for d in picks:
        out = GEN / f"layered-{d['id']}.pdf"
        if not out.exists():
            doc = pdfium.PdfDocument(d["path"])
            imgs = [doc[i].render(scale=200 / 72, grayscale=True).to_pil() for i in range(len(doc))]
            with tempfile.TemporaryDirectory() as tmp:
                tif = Path(tmp) / "scan.tif"
                imgs[0].save(tif, save_all=True, append_images=imgs[1:], dpi=(200, 200))
                with tesserocr.PyTessBaseAPI(
                    path=str(models_dir() / "tessdata"), lang="eng"
                ) as api:
                    api.SetVariable("tessedit_create_pdf", "1")
                    if not api.ProcessPages(str(Path(tmp) / "scan"), str(tif)):
                        continue
                shutil.copyfile(Path(tmp) / "scan.pdf", out)
        items.append(
            {
                "id": out.stem,
                "path": str(out),
                "key": d["key"],
                "set": "scans with another tool's text layer",
                "origin": d["origin"],
                "source_id": d["id"],
            }
        )
    return items


def make_real_scans(limit: int) -> list[dict]:
    """Download the real scans once (Parquet, pinned revision) and write one PDF per page."""
    import pyarrow.parquet as pq
    from PIL import Image

    REAL.mkdir(parents=True, exist_ok=True)
    items = []
    for name, (repo, rev, file, prefix) in REAL_SOURCES.items():
        local = REAL / f"{name}.parquet"
        if not local.exists():
            url = f"https://huggingface.co/datasets/{repo}/resolve/{rev}/{file}"
            with urllib.request.urlopen(url, timeout=300) as resp:  # noqa: S310 - fixed URL
                local.write_bytes(resp.read())
        rows = [r for r in pq.read_table(local).to_pylist() if r["id"].startswith(prefix)]
        for r in rows[:limit]:
            stem = f"{name}-{r['id']}"
            out, key = REAL / f"{stem}.pdf", REAL / f"{stem}.json"
            if not (out.exists() and key.exists()):
                img = Image.open(io.BytesIO(r["image"]["bytes"])).convert("RGB")
                w, h = img.size
                # FUNSD pages are about 100 dpi faxes of US letter; XFUND pages are 300 dpi scans
                dpi = 300.0 if name == "xfund" else h / 11
                k = 72 / dpi
                boxes = r["bboxes"]
                if name == "funsd":  # FUNSD boxes are given on a 0-1000 grid
                    boxes = [
                        [b[0] * w / 1000, b[1] * h / 1000, b[2] * w / 1000, b[3] * h / 1000]
                        for b in boxes
                    ]
                img.save(out, "PDF", resolution=dpi)
                key.write_text(
                    json.dumps(
                        {
                            "lang": "es" if name == "xfund" else "en",
                            "profile": "real",
                            "pages": [
                                {
                                    "size": [w * k, h * k],
                                    "words": r["words"],
                                    "boxes": [[v * k for v in b] for b in boxes],
                                }
                            ],
                        },
                        ensure_ascii=False,
                    )
                )
            items.append(
                {
                    "id": stem,
                    "path": str(out),
                    "key": str(key),
                    "set": f"real scans, {'Spanish' if name == 'xfund' else 'English'} forms "
                    f"({'XFUND' if name == 'xfund' else 'FUNSD'})",
                }
            )
    return items


# --------------------------------------------------------------------------- scoring


def _nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def layer_words(path: Path) -> list[list[list]]:
    """Per page, the words of the fixed PDF's text with boxes (points, top-left origin)."""
    from pdfminer.high_level import extract_pages
    from pdfminer.layout import LTChar

    pages = []
    # no layout analysis: characters in drawing order, which is the order the layer wrote
    for lp in extract_pages(str(path), laparams=None):
        h = lp.height
        chars: list[LTChar] = []

        def walk(node: object) -> None:
            if isinstance(node, LTChar):
                chars.append(node)
                return
            try:
                for child in node:  # type: ignore[attr-defined]
                    walk(child)
            except TypeError:
                pass

        walk(lp)
        words, cur = [], []
        for c in [*chars, None]:
            if c is None or not c.get_text().strip():
                if cur:
                    words.append(
                        [
                            "".join(x.get_text() for x in cur),
                            [
                                min(x.x0 for x in cur),
                                h - max(x.y1 for x in cur),
                                max(x.x1 for x in cur),
                                h - min(x.y0 for x in cur),
                            ],
                        ]
                    )
                cur = []
            else:
                cur.append(c)
        pages.append(words)
    return pages


def layer_text(path: Path) -> list[list[str]]:
    """Per page, the words of the OCR layer in the order it wrote them (its Tj strings)."""
    import pikepdf

    from a11y_engine.ocr.layer import FONT_KEY

    out = []
    with pikepdf.open(path) as pdf:
        for page in pdf.pages:
            words, ours = [], False
            for item in pikepdf.parse_content_stream(page):
                if isinstance(item, pikepdf.ContentStreamInlineImage):
                    continue
                op = str(item.operator)
                if op == "Tf":
                    ours = str(item.operands[0]) == FONT_KEY
                elif op == "Tj" and ours:
                    words += bytes(item.operands[0]).decode("utf-16-be", "replace").split()
            out.append(words)
    return out


def score_page(truth_words: list[str], truth_boxes: list[list[float]], got: list[list]) -> dict:
    """Characters by position: each read character goes to the true word under it."""
    from rapidfuzz.distance import Levenshtein

    keep = [i for i, w in enumerate(truth_words) if w.strip() and "(cid:" not in w]
    boxes = [truth_boxes[i] for i in keep]
    truth = [_nfc(truth_words[i]).replace(" ", "") for i in keep]
    grown = [
        (
            b[0] - 0.1 * (b[3] - b[1]),
            b[1] - 0.25 * (b[3] - b[1]),
            b[2] + 0.1 * (b[3] - b[1]),
            b[3] + 0.25 * (b[3] - b[1]),
        )
        for b in boxes
    ]
    assigned: dict[int, list[tuple[float, str]]] = defaultdict(list)
    inserted = 0
    for text, b in got:
        t = _nfc(text).replace(" ", "")
        if not t:
            continue
        cy = (b[1] + b[3]) / 2
        for k, ch in enumerate(t):
            x = b[0] + (k + 0.5) / len(t) * (b[2] - b[0])
            best = None
            for i, g in enumerate(grown):
                if g[0] <= x <= g[2] and g[1] <= cy <= g[3]:
                    d = abs((boxes[i][1] + boxes[i][3]) / 2 - cy)
                    if best is None or d < best[0]:
                        best = (d, i)
            if best is None:
                inserted += 1
            else:
                assigned[best[1]].append((x, ch))
    s = {
        "chars": 0,
        "errors": inserted,
        "words": len(truth),
        "exact": 0,
        "missed": 0,
        "accent_words": 0,
        "accent_exact": 0,
    }
    for i, t in enumerate(truth):
        p = "".join(ch for _, ch in sorted(assigned.get(i, [])))
        e = Levenshtein.distance(t, p)
        s["chars"] += len(t)
        s["errors"] += e
        s["exact"] += e == 0
        s["missed"] += not p
        if any((ord(c) > 127 and c.isalpha()) or c in "¿¡" for c in t):
            s["accent_words"] += 1
            s["accent_exact"] += e == 0
    return s


def _recall(truth: list[str], got: list[str]) -> float:
    from collections import Counter

    t = Counter(_nfc(w) for w in truth if any(c.isalnum() for c in w))
    g = Counter(_nfc(w) for w in got)
    return sum(min(n, g[w]) for w, n in t.items()) / max(sum(t.values()), 1)


# --------------------------------------------------------------------------- one file


def evaluate(item: dict, verapdf: str) -> dict:
    import pikepdf

    from a11y_engine.config import Settings
    from a11y_engine.pipeline import JobContext, run_pipeline
    from a11y_engine.pipeline.stages import (
        BaselineStage,
        DeliverStage,
        IntakeStage,
        JudgmentStage,
        LayoutStage,
        SettingsStage,
        StructureStage,
        TextLayerStage,
        ValidateStage,
    )

    src = Path(item["path"])
    row: dict = {k: v for k, v in item.items() if k not in ("path", "key")}
    with pikepdf.open(src) as pdf:
        row["pages"] = len(pdf.pages)
    work = Path(tempfile.mkdtemp(prefix="oeval-"))
    try:
        settings = Settings(verapdf_cmd=verapdf, claude_enabled=False, data_dir=work)
        ctx = JobContext("eval", src.name, src, work, settings)
        stages = [
            IntakeStage(),
            BaselineStage(),
            TextLayerStage(),
            LayoutStage(),
            JudgmentStage(),
            StructureStage(),
            SettingsStage(),
            ValidateStage(),
            DeliverStage(),
        ]
        t0 = time.perf_counter()
        results = {r.stage: r for r in run_pipeline(ctx, stages=stages)}
        row["seconds"] = round(time.perf_counter() - t0, 2)
        row["seconds_per_page"] = round(row["seconds"] / row["pages"], 2)
        # one file per worker process (max_tasks_per_child=1), like the job queue's
        # process per job, so this is one job's peak; veraPDF's Java runs as a child
        row["peak_rss_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)
        row["verapdf_peak_mb"] = round(
            resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024
        )
        tl = results.get("text_layer")
        ocr = ctx.facts.get("ocr")
        if ocr is not None:
            row["ocr_seconds_per_page"] = round(ocr.seconds / max(len(ocr.scanned), 1), 2)
            row["engines"] = [p.engine for p in ocr.read]
            row["turned"] = [p.turned for p in ocr.read]
            row["uncertain_pages"] = [p.index + 1 for p in ocr.read if p.uncertain]
            row["not_read"] = {str(k + 1): v for k, v in ocr.not_read.items()}
            row["picture_notes"] = sum(1 for p in ocr.read if p.pictures)
            row["pages_read"] = len(ocr.read)
        row["text_layer"] = tl.summary if tl else ""
        layout = results.get("layout")
        if layout is None or layout.status.value != "done" or "plan" not in ctx.facts:
            row["status"] = "not tagged: " + (layout.summary if layout else "?")
        v = results.get("validate")
        if v is not None:
            integ = v.data.get("integrity", {})
            row["pages_changed"] = integ.get("pages_with_changed_content", [])
            row["pages_rendering_differently"] = integ.get("pages_rendering_differently", [])
        if v is None or v.status.value != "done":
            row.setdefault("status", "validate failed: " + (v.summary if v else "?"))
            if v is not None:
                row["rules_newly_failing"] = v.data.get("rules_newly_failing", [])
            return row
        after = v.data["after"]
        row.setdefault("status", "tagged")
        row["failed_after"] = sorted(r["rule_id"] for r in after["failed"])
        row["clean"] = after["failed_rules"] == 0
        plan = ctx.facts.get("plan")
        if plan is not None:
            row["counts"] = plan.counts()
            row["open_items"] = len(plan.open_items())
            row["blocks_low_confidence"] = sum(
                1 for b in plan.blocks() if "ocr_low_confidence" in b.flags
            )
            if item.get("origin") == "synthetic" and item["set"] != "turned pages":
                from structure_eval import _structure_scores

                labels = json.loads((SYNTH / "labels.json").read_text())
                name = item.get("source_id", item["id"])
                row["structure"] = _structure_scores(plan, labels[f"{name}.pdf"])
        # the text layer, read back from the fixed file
        key = json.loads(Path(item["key"]).read_text())
        got = layer_words(ctx.facts["output_path"])
        if item["set"] == "turned pages":
            truth = key["pages"][0]["words"]
            row["word_recall"] = round(_recall(truth, layer_text(ctx.facts["output_path"])[0]), 4)
        else:
            totals: dict[str, int] = defaultdict(int)
            for page_key, page_got in zip(key["pages"], got, strict=False):
                for k, val in score_page(page_key["words"], page_key["boxes"], page_got).items():
                    totals[k] += val
            row["accuracy"] = dict(totals)
        return row
    except Exception as exc:  # report, never hide
        row["status"] = f"error: {type(exc).__name__}: {exc}"[:200]
        return row
    finally:
        shutil.rmtree(work, ignore_errors=True)


# --------------------------------------------------------------------------- summary


def summarise(rows: list[dict]) -> dict:
    out: dict = {}
    by: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by[r["set"]].append(r)
        if "profile" in r and r["set"].startswith("document"):
            by[f"profile {r['profile']}"].append(r)
    for name, rs in sorted(by.items()):
        acc: dict[str, int] = defaultdict(int)
        for r in rs:
            for k, v in r.get("accuracy", {}).items():
                acc[k] += v
        pages = sum(r["pages"] for r in rs)
        tagged = [r for r in rs if r.get("status") == "tagged"]
        s: dict = {
            "files": len(rs),
            "pages": pages,
            "tagged": len(tagged),
            "verapdf_clean": sum(1 for r in tagged if r.get("clean")),
            "pages_changed": sum(len(r.get("pages_changed", [])) for r in rs),
            "pages_rendering_differently": sum(
                len(r.get("pages_rendering_differently", [])) for r in rs
            ),
            "not_tagged": [f"{r['id']}: {r['status']}" for r in rs if r.get("status") != "tagged"],
            "rules_still_failing": dict(
                sorted(
                    {
                        rule: sum(rule in r.get("failed_after", []) for r in tagged)
                        for r in tagged
                        for rule in r.get("failed_after", [])
                    }.items()
                )
            ),
            "seconds_per_page": round(sum(r.get("seconds", 0) for r in rs) / max(pages, 1), 2),
            "ocr_seconds_per_page": round(
                statistics.mean(
                    [r["ocr_seconds_per_page"] for r in rs if "ocr_seconds_per_page" in r] or [0]
                ),
                2,
            ),
            "pages_read_by_paddleocr": sum(r.get("engines", []).count("paddleocr") for r in rs),
            "pages_uncertain": sum(len(r.get("uncertain_pages", [])) for r in rs),
            "peak_rss_mb": max((r.get("peak_rss_mb", 0) for r in rs), default=0),
            "verapdf_peak_mb": max((r.get("verapdf_peak_mb", 0) for r in rs), default=0),
        }
        if acc.get("chars"):
            s.update(
                {
                    "cer": round(acc["errors"] / acc["chars"], 4),
                    "word_accuracy": round(acc["exact"] / acc["words"], 4),
                    "words_missed": round(acc["missed"] / acc["words"], 4),
                    "accent_word_accuracy": round(acc["accent_exact"] / acc["accent_words"], 4)
                    if acc["accent_words"]
                    else None,
                }
            )
        if any("word_recall" in r for r in rs):
            s["word_recall"] = round(
                statistics.mean(r["word_recall"] for r in rs if "word_recall" in r), 4
            )
            # the image was turned `turn` degrees counter-clockwise; reading it upright takes
            # the rest of the circle
            s["turned_back"] = sum(
                1 for r in rs if r.get("turned") and (r["turned"][0] + r["turn"]) % 360 == 0
            )
        structure = [r["structure"] for r in rs if "structure" in r]
        if structure:
            s["heading_f1"] = round(statistics.mean(x["heading_f1"] for x in structure), 3)
            s["heading_level_acc"] = round(
                statistics.mean(x["heading_level_acc"] for x in structure), 3
            )
            s["order_tau"] = round(statistics.mean(x["order_tau"] for x in structure), 3)
        out[name] = s
    return out


def markdown(summary: dict) -> str:
    lines = [
        "| Set | Files (pages) | CER | Words exact | Missed | Accents | veraPDF clean | "
        "Pages changed | s/page |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for name, s in summary.items():
        if name.startswith("profile"):
            continue

        def pct(key: str) -> str:
            return f"{s[key]:.1%}" if s.get(key) is not None else "-"

        lines.append(
            f"| {name} | {s['files']} ({s['pages']}) | {pct('cer')} | {pct('word_accuracy')} | "
            f"{pct('words_missed')} | {pct('accent_word_accuracy')} | "
            f"{s['verapdf_clean']}/{s['tagged']} | {s['pages_changed']} | "
            f"{s['seconds_per_page']} |"
        )
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--verapdf", required=True)
    ap.add_argument("--workers", type=int, default=1, help="files at a time (timing needs 1)")
    ap.add_argument("--real", type=int, default=50, help="real scans per source")
    ap.add_argument("--small", action="store_true", help="a few files of each set")
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()
    docs = make_document_scans()
    items = (
        docs
        + make_turned_scans(docs)
        + make_layered_scans(docs)
        + make_real_scans(3 if args.small else args.real)
    )
    if args.small:
        picked: dict[str, int] = defaultdict(int)
        small = []
        for it in items:
            if picked[it["set"]] < 3:
                picked[it["set"]] += 1
                small.append(it)
        items = small
    t0 = time.perf_counter()
    # fresh worker processes (spawn), so memory is the engine's own, not this script's
    ctx = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(
        max_workers=args.workers, mp_context=ctx, max_tasks_per_child=1
    ) as pool:
        rows = list(pool.map(evaluate, items, [args.verapdf] * len(items)))
    for r in rows:
        print(
            f"{r['id'][:40]:40} {r.get('status', '?')[:40]:40} {r.get('seconds_per_page', '-')} s/p",
            flush=True,
        )
    summary = summarise(rows)
    result = {
        "generated": datetime.now(UTC).isoformat(timespec="seconds"),
        "minutes": round((time.perf_counter() - t0) / 60, 1),
        "summary": summary,
        "files": rows,
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(result, indent=1, ensure_ascii=False))
    print(markdown(summary))
    print(json.dumps(summary, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
