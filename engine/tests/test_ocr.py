"""OCR for scanned pages: detection, the invisible text layer, tagging and the real readers.

The layer tests need no OCR models: they write known words. The reader tests run Tesseract and
PaddleOCR for real and are skipped when A11Y_OCR_MODELS_DIR is not set (CI sets it).
"""

from __future__ import annotations

import io
import json
import os
from pathlib import Path

import numpy as np
import pikepdf
import pypdfium2 as pdfium
import pytest
from PIL import Image

from a11y_engine.ocr.detect import scan_file
from a11y_engine.ocr.layer import (
    FONT_KEY,
    OcrLine,
    OcrWord,
    PageText,
    add_text_layer,
    page_matrix,
    strip_layer,
)
from a11y_engine.ocr.read import OcrPage, OcrReport, _turn_back, drop_rules
from a11y_engine.pdf.text import extract_text
from a11y_engine.pipeline import JobContext, StageStatus, run_pipeline
from a11y_engine.structure.content import read_pages
from a11y_engine.structure.layout import analyse
from a11y_engine.structure.verify import drawing_equivalent, visual_diff

needs_models = pytest.mark.skipif(
    not os.environ.get("A11Y_OCR_MODELS_DIR"), reason="A11Y_OCR_MODELS_DIR is not set"
)


def make_scan(src: Path, dst: Path, dpi: int = 200, rotate: int = 0, pages: int = 1) -> Path:
    """An image-only copy of the first pages of a born-digital PDF, like a scanner makes."""
    doc = pdfium.PdfDocument(str(src))
    images = [
        doc[i].render(scale=dpi / 72, grayscale=True).to_pil().convert("L")
        for i in range(min(pages, len(doc)))
    ]
    buf = io.BytesIO()
    images[0].save(buf, "PDF", resolution=dpi, save_all=True, append_images=images[1:])
    dst.write_bytes(buf.getvalue())
    if rotate:
        with pikepdf.open(dst, allow_overwriting_input=True) as pdf:
            for p in pdf.pages:
                p.Rotate = rotate
            pdf.save(dst)
    return dst


def word(text: str, x0: float, y0: float, x1: float, y1: float, conf: float = 0.95) -> OcrWord:
    return OcrWord(text, ((x0, y0), (x1, y0), (x1, y1), (x0, y1)), conf)


@pytest.fixture
def scan(samples: Path, tmp_path: Path) -> Path:
    return make_scan(samples / "3-untagged-report.pdf", tmp_path / "scan.pdf")


def known_layer(scan: Path, out: Path, conf: float = 0.95) -> PageText:
    """Two lines of words at fixed pixel positions on a page rendered at 2 px per point."""
    pt = PageText(
        0,
        2.0,
        [
            OcrLine(
                [word("Annual", 100, 100, 220, 130, conf), word("report", 235, 100, 350, 130, conf)]
            ),
            OcrLine([word("Señalización", 100, 160, 330, 190, conf)]),
        ],
    )
    written = add_text_layer(scan, out, [pt])
    assert list(written) == [0] and len(written[0]) == 3
    return pt


# ------------------------------------------------------------------------------ detection


def test_detects_scans_and_born_digital_pages(samples: Path, scan: Path) -> None:
    assert [p.kind for p in scan_file(scan)] == ["scan"]
    assert scan_file(samples / "4-scanned-report.pdf")[0].needs_ocr
    born = scan_file(samples / "3-untagged-report.pdf")
    assert all(p.kind == "text" and not p.needs_ocr for p in born)


def test_a_scan_that_has_a_layer_keeps_it(scan: Path, tmp_path: Path) -> None:
    out = tmp_path / "with-layer.pdf"
    pt = PageText(
        0, 2.0, [OcrLine([word(f"word{i}", 50 + 60 * i, 100, 100 + 60 * i, 120) for i in range(8)])]
    )
    add_text_layer(scan, out, [pt])
    assert scan_file(out)[0].kind == "scan_with_layer"


# ------------------------------------------------------------------------------ the layer


def test_layer_changes_no_pixel_and_no_drawing_operator(scan: Path, tmp_path: Path) -> None:
    out = tmp_path / "layer.pdf"
    known_layer(scan, out)
    assert visual_diff(scan, out) == []
    assert drawing_equivalent(scan, out) == []
    text = extract_text(out)[0]
    assert "Annual report" in text and "Señalización" in text
    with pikepdf.open(out) as pdf:
        page = pdf.pages[0]
        assert FONT_KEY in page.Resources.Font
        font = page.Resources.Font[FONT_KEY]
        assert font.DescendantFonts[0].FontDescriptor.FontFile2 is not None  # embedded
        assert "/ToUnicode" in font


def test_drawing_check_still_catches_a_real_change(scan: Path, tmp_path: Path) -> None:
    out = tmp_path / "layer.pdf"
    known_layer(scan, out)
    with pikepdf.open(out, allow_overwriting_input=True) as pdf:
        page = pdf.pages[0]
        ops = list(pikepdf.parse_content_stream(page))
        # a visible line drawn among the layer's operators is not part of the layer
        ops.insert(-2, pikepdf.ContentStreamInstruction([0, 0], pikepdf.Operator("m")))
        page.Contents = pdf.make_stream(pikepdf.unparse_content_stream(ops))
        pdf.save(out)
    assert drawing_equivalent(scan, out) == [1]


def test_strip_layer_ignores_pages_without_one(samples: Path) -> None:
    with pikepdf.open(samples / "3-untagged-report.pdf") as pdf:
        items = list(pikepdf.parse_content_stream(pdf.pages[0]))
    assert strip_layer(items) is None


@pytest.mark.parametrize("rotate", [0, 90, 180, 270])
def test_words_land_where_they_were_read(samples: Path, tmp_path: Path, rotate: int) -> None:
    """A word read at pixel (u, v) of the rendered page sits there on the rendered page."""
    scan = make_scan(samples / "3-untagged-report.pdf", tmp_path / f"r{rotate}.pdf", rotate=rotate)
    out = tmp_path / f"o{rotate}.pdf"
    pt = PageText(0, 2.0, [OcrLine([word("Marker", 300, 400, 420, 430)])])
    add_text_layer(scan, out, [pt])
    doc = pdfium.PdfDocument(str(out))
    page = doc[0]
    textpage = page.get_textpage()
    left, bottom, right, top = textpage.get_charbox(0)
    with pikepdf.open(out) as pdf:
        m = page_matrix(pdf.pages[0], 2.0)
    # the matrix maps the word's pixel corners to the same user-space box PDFium reports
    corners = [(300, 400), (420, 430)]
    xs = [m[0] * u + m[2] * v + m[4] for u, v in corners]
    ys = [m[1] * u + m[3] * v + m[5] for u, v in corners]
    cx, cy = (left + right) / 2, (bottom + top) / 2
    assert min(xs) - 2 <= cx <= max(xs) + 2
    assert min(ys) - 2 <= cy <= max(ys) + 2


def test_turn_back_maps_corners_to_the_original_image() -> None:
    image = np.zeros((100, 60))
    image[10, 50] = 1
    for k in (1, 2, 3):
        turned = np.rot90(image, k)
        y, x = np.argwhere(turned == 1)[0]
        line = OcrLine([OcrWord("a", ((x + 0.5, y + 0.5),) * 4, 1.0)])  # type: ignore[arg-type]
        bx, by = _turn_back([line], k, image.shape)[0].words[0].quad[0]
        assert abs(bx - 50.5) < 1e-6 and abs(by - 10.5) < 1e-6


def test_drop_rules_cuts_table_lines() -> None:
    line = OcrLine(
        [word("|", 0, 0, 5, 10), word("|Plazo", 10, 0, 70, 10), word("6", 80, 0, 90, 10)]
    )
    assert drop_rules([line]) == 1
    assert [w.text for w in line.words] == ["Plazo", "6"]
    assert line.words[0].quad[0][0] == pytest.approx(20.0)  # the "|" sixth is cut off


def test_page_text_round_trips_through_json(scan: Path, tmp_path: Path) -> None:
    pt = known_layer(scan, tmp_path / "a.pdf")
    again = PageText.from_json(json.loads(json.dumps(pt.to_json())))
    add_text_layer(scan, tmp_path / "b.pdf", [again])
    with pikepdf.open(tmp_path / "a.pdf") as a, pikepdf.open(tmp_path / "b.pdf") as b:
        assert a.pages[0].Contents.read_bytes() == b.pages[0].Contents.read_bytes()


# ------------------------------------------------------------------------------ tagging


def test_layer_pages_are_tagged_and_flagged(scan: Path, tmp_path: Path) -> None:
    out = tmp_path / "layer.pdf"
    known_layer(scan, out, conf=0.3)
    report = OcrReport(scanned=[0], read=[OcrPage(0, "tesseract", 3, 0.3, 1.0, uncertain=True)])
    report.read[0].word_confidences = [0.3, 0.3, 0.3]
    plan = analyse(read_pages(out), None, report)
    assert plan.supported, plan.reason
    page = plan.pages[0]
    assert {"ocr", "ocr_uncertain"} <= set(page.flags)
    text = [b for b in page.blocks if b.role != "artifact"]
    assert text and all("ocr_low_confidence" in b.flags for b in text)
    scan_image = [
        b for b in page.blocks if b.role == "artifact" and b.artifact_kind == "background"
    ]
    assert scan_image, "the scanned image behind the text is an artifact"
    items = plan.open_items()
    assert any("uncertain" in i for i in items)
    assert any("low confidence" in i for i in items)
    # the reviewer's "all checked" clears the page notes too, so the file can be approved
    from a11y_engine.review import PlanEdits, apply_edits

    assert apply_edits(plan, PlanEdits(confirm_all=True)).open_items() == []


def test_a_scanner_layer_is_tagged_with_a_note(scan: Path, tmp_path: Path) -> None:
    out = tmp_path / "layer.pdf"
    known_layer(scan, out)
    plan = analyse(read_pages(out))
    assert plan.supported
    assert "scanner_text_layer" in plan.pages[0].flags
    assert any("scanner's own OCR" in i for i in plan.open_items())


def test_a_page_not_read_is_not_tagged(scan: Path) -> None:
    report = OcrReport(scanned=[0], not_read={0: "time budget used up; split the file"})
    plan = analyse(read_pages(scan), None, report)
    assert not plan.supported
    assert "not read" in plan.reason


def test_stored_words_are_put_back_without_reading(scan: Path, settings, tmp_path: Path) -> None:
    from a11y_engine.pipeline.stages import TextLayerStage

    pt = known_layer(scan, tmp_path / "first.pdf")
    ctx = JobContext("t", "scan.pdf", scan, tmp_path / "w", settings)
    ctx.work_dir.mkdir()
    ctx.facts["ocr_text"] = [pt.to_json()]
    res = TextLayerStage().run(ctx)
    assert res.status is StageStatus.DONE
    assert ctx.facts["ocr_pages"] == [0]
    assert "Annual report" in extract_text(ctx.current_path)[0]


def test_ocr_off_skips(scan: Path, settings, tmp_path: Path) -> None:
    from a11y_engine.pipeline.stages import TextLayerStage

    settings.ocr_enabled = False
    ctx = JobContext("t", "scan.pdf", scan, tmp_path, settings)
    assert TextLayerStage().run(ctx).status is StageStatus.SKIPPED


# ------------------------------------------------------------------------------ real OCR


def _recall(truth: str, got: str) -> float:
    """Share of the born-digital file's words that the OCR text holds (bullets aside)."""
    from collections import Counter

    t = Counter(w for w in truth.split() if any(c.isalnum() for c in w))
    g = Counter(got.split())
    return sum(min(n, g[w]) for w, n in t.items()) / max(sum(t.values()), 1)


@needs_models
def test_reads_a_scan_and_tags_it(samples: Path, scan: Path, settings, tmp_path: Path) -> None:
    ctx = JobContext("t", "scan.pdf", scan, tmp_path, settings)
    results = {r.stage: r for r in run_pipeline(ctx)}
    assert results["text_layer"].status is StageStatus.DONE, results["text_layer"].summary
    assert results["validate"].status is StageStatus.DONE, results["validate"].summary
    integrity = results["validate"].data["integrity"]
    assert integrity["pages_with_changed_content"] == []
    assert integrity["pages_rendering_differently"] == []
    truth = extract_text(samples / "3-untagged-report.pdf")[0]
    got = extract_text(ctx.facts["output_path"])[0]
    assert _recall(truth, got) > 0.95
    plan = ctx.facts["plan"]
    assert plan.pages[0].flags[0] == "ocr"
    assert any(b.role == "heading" for b in plan.blocks())


@needs_models
def test_reads_a_page_turned_on_its_side(samples: Path, tmp_path: Path) -> None:
    from a11y_engine.ocr.read import add_ocr_layer

    src = make_scan(samples / "3-untagged-report.pdf", tmp_path / "side.pdf", rotate=90)
    report = add_ocr_layer(src, tmp_path / "out.pdf")
    assert report.read and report.read[0].turned in (90, 270)
    truth = extract_text(samples / "3-untagged-report.pdf")[0]
    got = extract_text(tmp_path / "out.pdf")[0]
    assert _recall(truth, got) > 0.9


@needs_models
def test_a_noisy_scan_goes_to_paddleocr(tmp_path: Path) -> None:
    """A rough, low-resolution scan makes Tesseract unsure, so PaddleOCR reads it."""
    from a11y_engine.ocr.read import _read_page

    rng = np.random.default_rng(7)
    img = Image.new("L", (1700, 400), 255)
    from PIL import ImageDraw

    d = ImageDraw.Draw(img)
    for i, line in enumerate(["Fax number (614) 466-5087", "Number of pages including cover: 3"]):
        d.text((40, 40 + 150 * i), line, fill=0, font_size=60)
    arr = np.asarray(img.resize((425, 100)).resize((1700, 400)), dtype=np.float32)
    arr = np.clip(arr + rng.normal(0, 60, arr.shape), 0, 255).astype(np.uint8)
    rgb = np.stack([arr] * 3, -1)
    result, _, tess_conf = _read_page(rgb, "eng+spa", 2, 0.94)
    text = " ".join(w.text for ln in result.lines for w in ln.words)
    assert result.word_count() > 0 and "466" in text
    assert tess_conf is not None
    if tess_conf < 0.94:
        assert result.engine == "paddleocr"


def test_a_scanned_form_gets_its_language_from_the_ocr_languages(
    scan: Path, tmp_path: Path
) -> None:
    from a11y_engine.pdf.settings_fix import apply_settings_fixes

    labels = "Nombre Apellidos Fecha Dirección Teléfono Código postal Firma Ciudad Provincia"
    pt = PageText(
        0,
        2.0,
        [
            OcrLine(
                [
                    word(
                        t,
                        100 + 90 * (i % 5),
                        100 + 40 * (i // 5),
                        180 + 90 * (i % 5),
                        130 + 40 * (i // 5),
                    )
                    for i, t in enumerate(labels.split())
                ]
            )
        ],
    )
    layered = tmp_path / "layer.pdf"
    add_text_layer(scan, layered, [pt])
    plain = apply_settings_fixes(layered, tmp_path / "a.pdf", "form.pdf")
    assert "lang" in {s["rule"] for s in plain.skipped}  # too few common words to guess
    report = apply_settings_fixes(layered, tmp_path / "b.pdf", "form.pdf", choose_from=("en", "es"))
    change = {c.rule: c for c in report.changes}["lang"]
    assert change.after == "es" and change.source == "ocr_languages" and change.needs_review


def test_heading_sizes_read_from_a_scan_are_grouped_into_styles() -> None:
    from a11y_engine.structure.layout import size_groups

    group = size_groups([24.3, 23.1, 22.6, 17.9, 17.2, 16.4, 13.0])
    # line heights of one style vary by a few percent; they count as one size
    assert {group(s) for s in (24.3, 23.1, 22.6)} == {24.5}
    assert {group(s) for s in (17.9, 17.2, 16.4)} == {18.0}
    assert group(13.0) == 13.0
    exact = size_groups([12.0, 11.5], tol=0.0)
    assert exact(12.0) != exact(11.5)


@needs_models
def test_another_tools_text_layer_is_kept_and_tagged(scan: Path, settings, tmp_path: Path) -> None:
    """A scan with an OCR layer made elsewhere (Tesseract's PDF output, as OCRmyPDF and many
    scanners write) keeps that layer: nothing is read again, and the pages are tagged."""
    import pypdfium2 as pdfium
    import tesserocr

    from a11y_engine.ocr.engines import models_dir
    from a11y_engine.pipeline import JobContext, run_pipeline
    from a11y_engine.pipeline.stages import (
        IntakeStage,
        LayoutStage,
        StructureStage,
        TextLayerStage,
    )

    img = pdfium.PdfDocument(str(scan))[0].render(scale=200 / 72).to_pil()
    img.save(tmp_path / "page.png", dpi=(200, 200))
    with tesserocr.PyTessBaseAPI(path=str(models_dir() / "tessdata"), lang="eng") as api:
        api.SetVariable("tessedit_create_pdf", "1")
        assert api.ProcessPages(str(tmp_path / "other"), str(tmp_path / "page.png"))
    src = tmp_path / "other.pdf"
    (tmp_path / "work").mkdir()
    ctx = JobContext("t", src.name, src, tmp_path / "work", settings)
    stages = [IntakeStage(), TextLayerStage(), LayoutStage(), StructureStage()]
    results = {r.stage: r for r in run_pipeline(ctx, stages=stages)}
    assert "keep the scanner's own text" in results["text_layer"].summary
    assert not ctx.facts.get("ocr_pages")  # no second layer
    assert "plan" in ctx.facts, {k: (r.status, r.summary) for k, r in results.items()}
    plan = ctx.facts["plan"]
    assert plan.supported and "scanner_text_layer" in plan.pages[0].flags
    assert plan.counts().get("paragraph", 0) > 3
