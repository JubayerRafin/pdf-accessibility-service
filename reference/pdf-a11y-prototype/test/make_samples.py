import sys, os
from PIL import Image, ImageDraw, ImageFont
from docx import Document
from docx.shared import Inches, Pt
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

out = sys.argv[1]
os.makedirs(out, exist_ok=True)

# A simple bar chart picture
img = Image.new("RGB", (800, 420), "white")
d = ImageDraw.Draw(img)
try:
    f = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 22)
except Exception:
    f = ImageFont.load_default()
bars = [("2023", 180), ("2024", 240), ("2025", 300), ("2026", 360)]
for i, (lab, h) in enumerate(bars):
    x = 90 + i * 170
    d.rectangle([x, 380 - h, x + 100, 380], fill=(30, 90, 200))
    d.text((x + 25, 388), lab, fill="black", font=f)
d.text((20, 10), "Library visits per year (thousands)", fill="black", font=f)
chart = os.path.join(out, "chart.png")
img.save(chart)

def set_lang(doc, lang="en-US"):
    rpr = doc.styles["Normal"].element.get_or_add_rPr()
    l = OxmlElement("w:lang"); l.set(qn("w:val"), lang); rpr.append(l)

def build(path, alt_text):
    doc = Document()
    doc.core_properties.title = "Riverside Town Library Annual Report 2026"
    doc.core_properties.language = "en-US"
    set_lang(doc)
    doc.add_heading("Riverside Town Library Annual Report 2026", level=1)
    doc.add_paragraph("This report summarises how residents used the library during 2026 and what we plan for next year.")
    doc.add_heading("Visits", level=2)
    doc.add_paragraph("Visits grew every year since 2023, reaching 360,000 in 2026.")
    pic = doc.add_paragraph().add_run().add_picture(chart, width=Inches(5.5))
    docpr = pic._inline.docPr
    docpr.set("descr", alt_text or "")
    if not alt_text:
        docpr.set("title", "")
    doc.add_heading("Opening hours", level=2)
    t = doc.add_table(rows=3, cols=2)
    t.style = "Table Grid"
    for r, (a, b) in enumerate([("Day", "Hours"), ("Monday to Friday", "9 AM to 8 PM"), ("Saturday", "10 AM to 4 PM")]):
        t.cell(r, 0).text = a; t.cell(r, 1).text = b
    # mark first row as header row
    trpr = t.rows[0]._tr.get_or_add_trPr()
    h = OxmlElement("w:tblHeader"); trpr.append(h)
    doc.add_heading("Plans for 2027", level=2)
    for item in ["Longer Saturday hours", "A quiet study room", "Large-print and audio books"]:
        doc.add_paragraph(item, style="List Bullet")
    doc.save(path)

build(os.path.join(out, "report-alt.docx"), "Bar chart: library visits rose from 180,000 in 2023 to 360,000 in 2026.")
build(os.path.join(out, "report-noalt.docx"), "")
print("ok")
