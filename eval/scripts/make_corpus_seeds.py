"""Make the small seed PDFs in eval/corpus/seeds. Run once by hand; the output is committed.

The seeds cover producers and languages the public sources lack: LibreOffice Writer, Impress
and Calc (tagged and untagged, English and Korean), a ReportLab form, a ReportLab Korean file
whose font is not embedded, and image-only "scans". eval/scripts/corpus.py then derives
encrypted, compressed, linearized, updated, damaged and very large variants from them.

Needs: LibreOffice (soffice), python-docx, python-pptx, reportlab, img2pdf, Pillow, and the
Nanum Gothic font (OFL, google/fonts) installed for the Korean files.
Usage: python3 eval/scripts/make_corpus_seeds.py [--font path/to/NanumGothic-Regular.ttf]
"""

from __future__ import annotations

import argparse
import io
import json
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "eval/corpus/seeds"

EN = {
    "title": "Riverside Clinic Patient Guide",
    "h1": "Before your visit",
    "p": [
        "Bring your health insurance card and a list of the medicines you take.",
        "Arrive fifteen minutes early to fill in the registration form.",
    ],
    "h2": "Opening hours",
    "items": ["Monday to Friday: 9 AM to 6 PM", "Saturday: 9 AM to 1 PM", "Sunday: closed"],
    "table": [["Service", "Floor", "Phone"], ["Reception", "1", "02-123-4567"], ["Pharmacy", "2", "02-123-4568"]],
}
KO = {
    "title": "리버사이드 병원 환자 안내서",
    "h1": "방문 전에",
    "p": [
        "건강보험증과 복용 중인 약 목록을 가져오세요.",
        "접수 양식을 작성하려면 15분 일찍 도착하세요.",
    ],
    "h2": "진료 시간",
    "items": ["월요일부터 금요일: 오전 9시부터 오후 6시", "토요일: 오전 9시부터 오후 1시", "일요일: 휴진"],
    "table": [["진료", "층", "전화"], ["접수", "1", "02-123-4567"], ["약국", "2", "02-123-4568"]],
}

TAGGED = '{"UseTaggedPDF":{"type":"boolean","value":"true"},"ExportBookmarks":{"type":"boolean","value":"true"}}'
UNTAGGED = '{"UseTaggedPDF":{"type":"boolean","value":"false"}}'


def soffice(src: Path, out_dir: Path, filt: str, tagged: bool) -> Path:
    opts = TAGGED if tagged else UNTAGGED
    subprocess.run(
        ["soffice", "--headless", "--convert-to", f"pdf:{filt}:{opts}", "--outdir", str(out_dir), str(src)],
        check=True,
        capture_output=True,
        timeout=180,
    )
    return out_dir / (src.stem + ".pdf")


def chart_png(font: str | None, label: str) -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (480, 240), "white")
    d = ImageDraw.Draw(img)
    f = ImageFont.truetype(font, 18) if font else ImageFont.load_default()
    for i, h in enumerate([60, 110, 150, 190]):
        d.rectangle([40 + i * 105, 220 - h, 110 + i * 105, 220], fill=(37, 99, 235))
    d.text((40, 10), label, fill="black", font=f)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def writer_doc(t: dict, lang: str, font: str | None, path: Path) -> None:
    from docx import Document
    from docx.oxml.ns import qn
    from docx.shared import Inches

    doc = Document()
    doc.core_properties.title = t["title"]
    doc.core_properties.language = lang
    # The document language lives in the style defaults; LibreOffice turns it into /Lang.
    for el in doc.styles.element.iter(qn("w:lang")):
        el.set(qn("w:val"), lang)
        el.set(qn("w:eastAsia"), lang)
    style = doc.styles["Normal"]
    rpr = style.element.get_or_add_rPr()
    if font:
        style.font.name = "NanumGothic"
        rpr.rFonts.set(qn("w:eastAsia"), "NanumGothic")
    doc.add_heading(t["title"], 0)
    doc.add_heading(t["h1"], 1)
    for p in t["p"]:
        doc.add_paragraph(p)
    pic = doc.add_picture(io.BytesIO(chart_png(font, t["h2"])), width=Inches(4))
    del pic
    # Picture description (alt text) as Word stores it: docPr/@descr.
    for el in doc.element.body.iter(qn("wp:docPr")):
        el.set("descr", t["h2"] + ": " + ", ".join(t["items"]))
    doc.add_heading(t["h2"], 1)
    for it in t["items"]:
        doc.add_paragraph(it, style="List Bullet")
    rows = t["table"]
    tbl = doc.add_table(rows=len(rows), cols=len(rows[0]))
    tbl.style = "Table Grid"
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            tbl.cell(r, c).text = v
    doc.save(str(path))


def impress_doc(t: dict, path: Path) -> None:
    from pptx import Presentation

    prs = Presentation()
    prs.core_properties.title = t["title"]
    s = prs.slides.add_slide(prs.slide_layouts[0])
    s.shapes.title.text = t["title"]
    s.placeholders[1].text = t["h1"]
    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = t["h2"]
    s.placeholders[1].text = "\n".join(t["items"])
    prs.save(str(path))


def calc_csv(t: dict, path: Path) -> None:
    path.write_text("\n".join(",".join(r) for r in t["table"] * 30) + "\n", encoding="utf-8")


def reportlab_form(path: Path) -> None:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=A4)
    c.setTitle("Library card application")
    c.setFont("Helvetica-Bold", 18)
    c.drawString(72, 770, "Library card application")
    c.setFont("Helvetica", 12)
    form = c.acroForm
    c.drawString(72, 720, "Full name")
    form.textfield(name="name", tooltip="Full name", x=180, y=710, width=250, height=20)
    c.drawString(72, 680, "Email")
    form.textfield(name="email", x=180, y=670, width=250, height=20)  # no tooltip on purpose
    c.drawString(72, 640, "Send me the newsletter")
    form.checkbox(name="news", tooltip="Send me the newsletter", x=250, y=636, size=16)
    c.showPage()
    c.save()


def reportlab_korean_cid(path: Path) -> None:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfgen import canvas

    # A CID font that is only named, not embedded: common in older Korean office output.
    pdfmetrics.registerFont(UnicodeCIDFont("HYSMyeongJo-Medium"))
    c = canvas.Canvas(str(path))
    c.setTitle(KO["title"])
    c.setFont("HYSMyeongJo-Medium", 16)
    y = 780
    for line in [KO["title"], KO["h1"], *KO["p"], KO["h2"], *KO["items"]]:
        c.drawString(72, y, line)
        y -= 28
    c.showPage()
    c.save()


def scan(t: dict, font: str | None, path: Path, pages: int = 2) -> None:
    import img2pdf
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    imgs = []
    f = ImageFont.truetype(font, 34) if font else ImageFont.load_default()
    for n in range(pages):
        img = Image.new("L", (1240, 1754), 250)
        d = ImageDraw.Draw(img)
        y = 120
        for line in [t["title"], t["h1"], *t["p"], t["h2"], *t["items"], f"- {n + 1} -"]:
            d.text((110, y), line, fill=25, font=f)
            y += 70
        img = img.rotate(0.6, fillcolor=250).filter(ImageFilter.GaussianBlur(0.6))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=70)
        imgs.append(buf.getvalue())
    path.write_bytes(img2pdf.convert(imgs, dpi=150))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--font", default=str(Path.home() / ".fonts/NanumGothic-Regular.ttf"))
    font = ap.parse_args().font
    OUT.mkdir(parents=True, exist_ok=True)
    made: dict[str, str] = {}
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        for key, text, lang in [("en", EN, "en-US"), ("ko", KO, "ko-KR")]:
            docx = t / f"writer-{key}.docx"
            writer_doc(text, lang, font if key == "ko" else None, docx)
            for tagged in (True, False):
                pdf = soffice(docx, t, "writer_pdf_Export", tagged)
                name = f"libreoffice-writer-{'tagged' if tagged else 'untagged'}-{key}.pdf"
                (OUT / name).write_bytes(pdf.read_bytes())
                made[name] = f"LibreOffice Writer from a .docx, {'tagged' if tagged else 'untagged'}, {lang}"
            scan(text, font if key == "ko" else None, OUT / f"scan-{key}.pdf")
            made[f"scan-{key}.pdf"] = f"Image-only pages (no text layer), {lang}"
        pptx = t / "slides-en.pptx"
        impress_doc(EN, pptx)
        (OUT / "libreoffice-impress-tagged-en.pdf").write_bytes(
            soffice(pptx, t, "impress_pdf_Export", True).read_bytes()
        )
        made["libreoffice-impress-tagged-en.pdf"] = "LibreOffice Impress from a .pptx, tagged"
        csv = t / "table-ko.csv"
        calc_csv(KO, csv)
        (OUT / "libreoffice-calc-untagged-ko.pdf").write_bytes(
            soffice(csv, t, "calc_pdf_Export", False).read_bytes()
        )
        made["libreoffice-calc-untagged-ko.pdf"] = "LibreOffice Calc from a .csv, untagged, Korean"
    reportlab_form(OUT / "reportlab-form-en.pdf")
    made["reportlab-form-en.pdf"] = "ReportLab AcroForm, one field without a description"
    reportlab_korean_cid(OUT / "reportlab-korean-font-not-embedded.pdf")
    made["reportlab-korean-font-not-embedded.pdf"] = "ReportLab Korean text in a CID font that is not embedded"
    (OUT / "seeds.json").write_text(json.dumps(made, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    for k in sorted(made):
        print(f"{(OUT / k).stat().st_size:>8}  {k}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
