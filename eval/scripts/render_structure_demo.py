"""Draw what the engine found on two pages: roles as coloured boxes, reading order as numbers.

    engine/.venv/bin/python eval/scripts/render_structure_demo.py
writes docs/media/structure-demo.png (a Word-style report and a two-column paper).
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from a11y_engine.structure.content import read_pages
from a11y_engine.structure.layout import analyse
from a11y_engine.structure.verify import render_png

ROOT = Path(__file__).resolve().parents[2]
COLORS = {
    "heading": (34, 211, 238),
    "paragraph": (59, 130, 246),
    "list_item": (52, 211, 153),
    "caption": (251, 191, 36),
    "figure": (248, 113, 113),
    "artifact": (107, 122, 153),
}
SCALE = 1.5


def panel(pdf: Path, page_index: int, label: str) -> Image.Image:
    import io

    plan = analyse(read_pages(pdf))
    pp = plan.pages[page_index]
    img = Image.open(io.BytesIO(render_png(pdf, page_index, SCALE))).convert("RGBA")
    over = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(over)
    font = ImageFont.load_default(size=18)
    by = {b.id: b for b in pp.blocks}
    for b in pp.blocks:
        x0, y0, x1, y1 = b.bbox
        box = [x0 * SCALE, (pp.height - y1) * SCALE, x1 * SCALE, (pp.height - y0) * SCALE]
        c = COLORS[b.role]
        d.rectangle(box, outline=(*c, 255), width=3, fill=(*c, 40))
    for n, bid in enumerate(pp.order, start=1):
        b = by[bid]
        x, y = b.bbox[0] * SCALE, (pp.height - b.bbox[3]) * SCALE
        d.rectangle([x - 2, y - 2, x + 30, y + 22], fill=(7, 11, 24, 230))
        d.text((x + 3, y), str(n), fill=(255, 255, 255, 255), font=font)
    out = Image.alpha_composite(img, over).convert("RGB")
    title = Image.new("RGB", (out.width, 44), (7, 11, 24))
    ImageDraw.Draw(title).text((12, 10), label, fill=(234, 241, 255), font=font)
    both = Image.new("RGB", (out.width, out.height + 44), (7, 11, 24))
    both.paste(title, (0, 0))
    both.paste(out, (0, 44))
    return both


def main() -> None:
    a = panel(ROOT / "eval/datasets/synthetic/04-report.pdf", 0, "Word-style report")
    paper = sorted((ROOT / "eval/datasets/pdf-accessibility-benchmark/data/inputs/"
                    "functional_hyperlinks").rglob("*.pdf"))
    b = None
    for p in paper:
        try:
            plan = analyse(read_pages(p))
        except Exception:
            continue
        if plan.supported and any("columns" in f or True for f in plan.pages[0].flags) and \
                len(plan.pages[0].order) > 12:
            b = panel(p, 0, "Two-column paper (benchmark)")
            break
    panels = [a] + ([b] if b else [])
    h = max(p.height for p in panels)
    panels = [p.resize((int(p.width * h / p.height), h)) for p in panels]
    legend_h = 50
    sheet = Image.new("RGB", (sum(p.width for p in panels) + 20 * (len(panels) - 1),
                              h + legend_h), (7, 11, 24))
    x = 0
    for p in panels:
        sheet.paste(p, (x, 0))
        x += p.width + 20
    d = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=18)
    x = 12
    for role, c in COLORS.items():
        name = {"artifact": "decoration (not read)", "list_item": "list item"}.get(role, role)
        d.rectangle([x, h + 16, x + 18, h + 34], fill=c)
        d.text((x + 26, h + 14), name, fill=(234, 241, 255), font=font)
        x += 40 + int(d.textlength(name, font=font))
    d.text((x + 10, h + 14), "numbers = reading order", fill=(154, 168, 199), font=font)
    out = ROOT / "docs/media/structure-demo.png"
    sheet.thumbnail((1600, 1600))
    sheet.quantize(colors=128, method=Image.Quantize.MEDIANCUT).save(out, optimize=True)
    print(out, sheet.size)


if __name__ == "__main__":
    sys.exit(main())
