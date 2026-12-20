from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pikepdf
import pytest

from a11y_engine.config import Settings

SAMPLES = Path(__file__).resolve().parents[2] / "reference" / "pdf-a11y-prototype" / "samples"
FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def samples() -> Path:
    return SAMPLES


@pytest.fixture
def fake_verapdf(tmp_path: Path) -> str:
    """A stand-in CLI: prints the tagged-file report for files whose catalog has /StructTreeRoot,
    otherwise the untagged report minus the rules our settings fixes address."""
    script = tmp_path / "fake_verapdf.py"
    script.write_text(
        f"""
import json, sys
import pikepdf
path = sys.argv[-1]
fx = {str(FIXTURES)!r}
with pikepdf.open(path) as pdf:
    tagged = "/StructTreeRoot" in pdf.Root
    display = bool(pdf.Root.get("/ViewerPreferences", {{}}).get("/DisplayDocTitle", False))
    has_meta = "/Metadata" in pdf.Root
name = "verapdf_tagged.json" if tagged else "verapdf_untagged.json"
data = json.load(open(fx + "/" + name))
vr = data["report"]["jobs"][0]["validationResult"]
vr = vr[0] if isinstance(vr, list) else vr
keep = []
for r in vr["details"]["ruleSummaries"]:
    rid = f"{{r['clause']}}-{{r['testNumber']}}"
    if rid == "7.1-10" and display: continue
    if rid == "7.1-8" and has_meta: continue
    keep.append(r)
vr["details"]["ruleSummaries"] = keep
vr["details"]["failedRules"] = len(keep)
print(json.dumps(data))
"""
    )
    return f"{sys.executable} {script}"


@pytest.fixture
def settings(tmp_path: Path, fake_verapdf: str) -> Settings:
    return Settings(
        data_dir=tmp_path / "var",
        database_url=f"sqlite:///{tmp_path / 'jobs.db'}",
        signing_secret="test-secret-123",
        verapdf_cmd=fake_verapdf,
        public_base_url="http://testserver",
        claude_enabled=False,
        reviewer_token="review-token-123",
        anonymous_jobs=True,
    )


@pytest.fixture
def untagged_pdf(tmp_path: Path, samples: Path) -> Path:
    dst = tmp_path / "untagged.pdf"
    shutil.copyfile(samples / "3-untagged-report.pdf", dst)
    return dst


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


def make_pdf(path: Path, pages: int = 1, title: str | None = None) -> Path:
    pdf = pikepdf.new()
    for _ in range(pages):
        pdf.add_blank_page()
    if title is not None:
        pdf.docinfo["/Title"] = title
    pdf.save(path)
    return path


def make_text_pdf(
    path: Path,
    pages: list[list[tuple]],
    images: dict[int, list[tuple[float, float, float, float]]] | None = None,
    links: dict[int, list[tuple[tuple[float, float, float, float], str]]] | None = None,
    size: tuple[float, float] = (612, 792),
) -> Path:
    """Untagged PDF with Helvetica text. Each page is a list of (x, y, size, text[, bold]).

    images: page index -> boxes drawn with a small gray image XObject.
    links: page index -> (rect, uri) link annotations.
    """
    pdf = pikepdf.new()
    font = pdf.make_indirect(
        pikepdf.Dictionary(
            Type=pikepdf.Name.Font,
            Subtype=pikepdf.Name.Type1,
            BaseFont=pikepdf.Name.Helvetica,
            Encoding=pikepdf.Name.WinAnsiEncoding,
        )
    )
    bold = pdf.make_indirect(
        pikepdf.Dictionary(
            Type=pikepdf.Name.Font,
            Subtype=pikepdf.Name("/Type1"),
            BaseFont=pikepdf.Name("/Helvetica-Bold"),
            Encoding=pikepdf.Name.WinAnsiEncoding,
        )
    )
    img = pikepdf.Stream(pdf, bytes([128] * 16))
    img.Type = pikepdf.Name.XObject
    img.Subtype = pikepdf.Name.Image
    img.Width, img.Height, img.BitsPerComponent = 4, 4, 8
    img.ColorSpace = pikepdf.Name.DeviceGray
    for i, items in enumerate(pages):
        ops = []
        for item in items:
            x, y, sz, text = item[:4]
            f = "/F2" if len(item) > 4 and item[4] else "/F1"
            safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            ops.append(f"BT {f} {sz} Tf {x} {y} Td ({safe}) Tj ET")
        for x0, y0, x1, y1 in (images or {}).get(i, []):
            ops.append(f"q {x1 - x0} 0 0 {y1 - y0} {x0} {y0} cm /Im1 Do Q")
        ops.append("0.5 w 72 40 m 540 40 l S")
        page = pdf.add_blank_page(page_size=size)
        page.obj.Resources = pikepdf.Dictionary(
            Font=pikepdf.Dictionary(F1=font, F2=bold), XObject=pikepdf.Dictionary(Im1=img)
        )
        page.obj.Contents = pdf.make_stream("\n".join(ops).encode("latin-1"))
        annots = []
        for rect, uri in (links or {}).get(i, []):
            annots.append(
                pdf.make_indirect(
                    pikepdf.Dictionary(
                        Type=pikepdf.Name.Annot,
                        Subtype=pikepdf.Name.Link,
                        Rect=list(rect),
                        Border=[0, 0, 0],
                        A=pikepdf.Dictionary(S=pikepdf.Name.URI, URI=pikepdf.String(uri)),
                    )
                )
            )
        if annots:
            page.obj.Annots = pikepdf.Array(annots)
    pdf.save(path)
    return path


@pytest.fixture
def report_pdf(tmp_path: Path) -> Path:
    """A two-page report: title, headings, paragraphs, a list, a picture, footer, a link."""
    p1 = [
        (72, 720, 20, "Annual Water Quality Report", True),
        (72, 690, 11, "This report explains the quality of drinking water in 2026."),
        (72, 676, 11, "It covers testing, results and what residents can do."),
        (72, 640, 14, "Testing", True),
        (72, 620, 11, "We tested water at forty sites every month during the year."),
        (72, 584, 14, "What you can do", True),
        (72, 564, 11, "\x95 Run the tap for a minute in the morning"),
        (72, 550, 11, "\x95 Clean the aerator on each tap twice a year"),
        (72, 400, 9, "Figure 1. Sites tested by month."),
        (72, 60, 9, "Riverside Water Board"),
        (530, 60, 9, "1"),
    ]
    p2 = [
        (72, 720, 14, "Results", True),
        (72, 700, 11, "All samples met the limits. Read more at the board website."),
        (72, 60, 9, "Riverside Water Board"),
        (530, 60, 9, "2"),
    ]
    return make_text_pdf(
        tmp_path / "report.pdf",
        [p1, p2],
        images={0: [(72, 420, 300, 530)]},
        links={1: [((300, 696, 420, 712), "https://example.org/water")]},
    )
