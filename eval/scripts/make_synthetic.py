"""Make the synthetic Word-style evaluation set with known structure.

Each document is written as HTML with headings, paragraphs, bullet and numbered lists, a
chart picture with a caption, links and a running header and footer, then exported by
LibreOffice Writer *without* tags, the way many offices save PDFs today. Because we wrote
the source, the right headings, levels and reading order are known exactly (labels.json).

Run with the engine's Python (Pillow): engine/.venv/bin/python eval/scripts/make_synthetic.py
Needs `soffice` (LibreOffice) on the PATH. The output is committed, so CI does not need it.
"""

from __future__ import annotations

import base64
import json
import random
import subprocess
import tempfile
from html import escape
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "eval" / "datasets" / "synthetic"

KINDS = {
    "agenda": ("Council Meeting Agenda", ["Call to order", "Public comments", "Budget", "Parks",
                                          "Next meeting"]),
    "minutes": ("Board Meeting Minutes", ["Attendance", "Decisions", "Library hours", "Roads",
                                          "Actions"]),
    "policy": ("Leave Policy", ["Purpose", "Who this covers", "Annual leave", "Sick leave",
                                "How to ask for leave", "Contact"]),
    "report": ("Annual Water Quality Report", ["Summary", "Testing", "Results", "What you can do",
                                               "Questions"]),
    "notice": ("Public Notice: Road Works", ["What is happening", "When", "Detours", "Contact"]),
    "newsletter": ("School Newsletter", ["From the principal", "Events", "Sports", "Reminders"]),
}
SUBJECTS = ["The council", "Residents", "The library", "Staff", "The board", "Parents", "Our team",
            "The school", "Volunteers", "The department"]
VERBS = ["reviewed", "approved", "discussed", "planned", "updated", "measured", "shared",
         "improved", "checked", "explained"]
OBJECTS = ["the budget for next year", "the opening hours", "the safety plan", "the road schedule",
           "the results of the survey", "the new reading room", "water samples from forty sites",
           "the timetable", "the parking rules", "the playground repairs"]
ENDS = ["after the last meeting.", "in March.", "with local groups.", "for every ward.",
        "before the holidays.", "as promised.", "on the website.", "at no extra cost."]
ITEMS = ["Run the tap for a minute in the morning", "Bring a photo ID", "Park on the east side",
         "Register before Friday", "Recycle paper and cans", "Use the side entrance",
         "Call ahead if you need help with access", "Check the website for changes"]


def sentence(rng: random.Random) -> str:
    return f"{rng.choice(SUBJECTS)} {rng.choice(VERBS)} {rng.choice(OBJECTS)} {rng.choice(ENDS)}"


def chart(path: Path, rng: random.Random) -> None:
    im = Image.new("RGB", (600, 300), "white")
    d = ImageDraw.Draw(im)
    for i in range(5):
        h = rng.randint(40, 260)
        d.rectangle([40 + i * 110, 290 - h, 120 + i * 110, 290], fill=(37, 99, 235))
    d.line([30, 290, 580, 290], fill="black", width=2)
    im.save(path)


def document(n: int, kind: str, rng: random.Random, folder: Path) -> tuple[str, dict]:
    title, sections = KINDS[kind]
    title = f"{title} {2026 - n % 3}"
    org = rng.choice(["Riverside", "Lakeview", "Oak Hill", "Maple Grove"])
    headings: list[tuple[str, int]] = [(title, 1)]
    order: list[str] = [title]
    figures = 0
    parts = [
        '<html><head><meta charset="utf-8"><title></title></head><body>',
        f'<div title="header"><p>{escape(org)} · {escape(kind.title())}</p></div>',
        f"<h1>{escape(title)}</h1>",
    ]
    long_doc = n % 3 == 0
    for s, name in enumerate(sections):
        parts.append(f"<h2>{escape(name)}</h2>")
        headings.append((name, 2))
        order.append(name)
        for _ in range(rng.randint(1, 3 if long_doc else 2)):
            p = " ".join(sentence(rng) for _ in range(rng.randint(2, 5 if long_doc else 3)))
            parts.append(f"<p>{escape(p)}</p>")
            order.append(p)
        if s % 2 == 1:
            tag = "ol" if (n + s) % 3 == 0 else "ul"
            items = rng.sample(ITEMS, rng.randint(2, 4))
            parts.append(f"<{tag}>" + "".join(f"<li>{escape(i)}</li>" for i in items) + f"</{tag}>")
            order.extend(items)
        if s == 1 and n % 2 == 0:
            figures += 1
            img = folder / f"chart-{n}.png"
            chart(img, rng)
            data = base64.b64encode(img.read_bytes()).decode()
            parts.append(
                f'<p><img src="data:image/png;base64,{data}" width="360" height="180" alt=""></p>'
            )
            cap = f"Figure {figures}. {rng.choice(OBJECTS).capitalize()} by month."
            parts.append(f"<p>{escape(cap)}</p>")
            order.append(cap)
        if s == 2 and long_doc:
            sub = f"{name} details"
            parts.append(f"<h3>{escape(sub)}</h3>")
            headings.append((sub, 3))
            order.append(sub)
            p = " ".join(sentence(rng) for _ in range(3))
            parts.append(f"<p>{escape(p)}</p>")
            order.append(p)
        if s == len(sections) - 1:
            link = "Read more on the website."
            parts.append(f'<p>Read more on <a href="https://example.org/{kind}">the website</a>.</p>')
            order.append(link)
    parts.append('<div title="footer"><p>Page <sdfield type=PAGE subtype=RANDOM format=PAGE>1'
                 "</sdfield></p></div></body></html>")
    return "\n".join(parts), {"kind": kind, "headings": headings, "order": order,
                               "figures": figures}


def main() -> None:
    rng = random.Random(2026)
    OUT.mkdir(parents=True, exist_ok=True)
    labels: dict[str, dict] = {}
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        names = []
        for n in range(24):
            kind = list(KINDS)[n % len(KINDS)]
            html, label = document(n, kind, rng, folder)
            name = f"{n + 1:02d}-{kind}"
            (folder / f"{name}.html").write_text(html, encoding="utf-8")
            labels[f"{name}.pdf"] = label
            names.append(str(folder / f"{name}.html"))
        subprocess.run(
            [
                "soffice", "--headless", "--infilter=HTML (StarWriter)",
                "--convert-to",
                'pdf:writer_pdf_Export:{"UseTaggedPDF":{"type":"boolean","value":"false"}}',
                "--outdir", str(OUT), *names,
            ],
            check=True, capture_output=True, timeout=600,
        )
    (OUT / "labels.json").write_text(json.dumps(labels, indent=1, ensure_ascii=False))
    print(f"{len(labels)} files in {OUT}")


if __name__ == "__main__":
    main()
