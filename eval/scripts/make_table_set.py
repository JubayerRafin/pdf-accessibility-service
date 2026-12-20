"""Make the table test set's own files: Word-style PDFs with known tables, via LibreOffice.

usage: python eval/scripts/make_table_set.py [OUTDIR]   (default eval/datasets/tables/made)

Writes OUTDIR/sNN-*.pdf (untagged, like most files customers send) and OUTDIR/key.json with
each table's rows and cells: {text, rs, cs, th, img}. The files are committed, so CI and the
table evaluation do not need LibreOffice. Kinds: ruled, no lines, merged cells with two header
rows (ruled and rules only), pictures in cells (ruled and no lines), one table over four
pages, row headers with shaded rows, long wrapped text with empty cells, and a page with no
table at all.
"""

from __future__ import annotations

import html
import json
import random
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "eval/datasets/tables/made"
OUT.mkdir(parents=True, exist_ok=True)
IMG = OUT / "img"
IMG.mkdir(exist_ok=True)
rng = random.Random(7)

LOREM = (
    "The council reviewed the quarterly figures and agreed to publish the summary below. "
    "Members asked for the full breakdown to be shared with residents before the next meeting. "
)


def C(text="", rs=1, cs=1, th=False, img=None):
    return {"text": text, "rs": rs, "cs": cs, "th": th, "img": img}


def icon(name: str, color: str, shape: str) -> str:
    p = IMG / f"{name}.png"
    im = Image.new("RGB", (120, 80), "white")
    d = ImageDraw.Draw(im)
    if shape == "circle":
        d.ellipse((20, 5, 90, 75), fill=color)
    elif shape == "box":
        d.rectangle((15, 15, 105, 65), fill=color)
    else:
        d.polygon([(60, 5), (110, 75), (10, 75)], fill=color)
    im.save(p)
    return str(p)


def table_html(rows, style: str) -> str:
    border = {
        "grid": 'border="1" cellpadding="4" cellspacing="0" style="border-collapse:collapse"',
        "none": 'border="0" cellpadding="4" cellspacing="0"',
        "rules": 'border="0" cellpadding="4" cellspacing="0" style="border-top:2px solid black;border-bottom:2px solid black"',
        "zebra": 'border="0" cellpadding="4" cellspacing="0"',
    }[style]
    out = [f"<table {border} width='100%'>"]
    head_rows = [r for r in rows if r and all(c["th"] for c in r) and rows.index(r) < 3]
    for i, r in enumerate(rows):
        bg = ' bgcolor="#e8e8e8"' if style == "zebra" and i % 2 == 1 else ""
        out.append(f"<tr{bg}>")
        for c in r:
            tag = "th" if c["th"] else "td"
            attrs = ""
            if c["rs"] > 1:
                attrs += f' rowspan="{c["rs"]}"'
            if c["cs"] > 1:
                attrs += f' colspan="{c["cs"]}"'
            if style == "rules" and r in head_rows:
                attrs += ' style="border-bottom:1px solid black"'
            align = ' align="left"' if tag == "th" else ""
            body = html.escape(c["text"])
            if c["img"]:
                import base64

                b64 = base64.b64encode(Path(c["img"]).read_bytes()).decode()
                body = f'<img src="data:image/png;base64,{b64}" width="60" height="40"><br>' + body
            out.append(f"<{tag}{attrs}{align}>{body}</{tag}>")
        out.append("</tr>")
    out.append("</table>")
    return "\n".join(out)


docs: list[tuple[str, list]] = []  # (name, [("p", text) | ("h", text) | ("t", rows, style)])
gt: list[dict] = []

# s01: ruled simple + borderless numeric
r1 = [
    [
        C("Service", th=True),
        C("Requests", th=True),
        C("Resolved", th=True),
        C("Median days", th=True),
    ]
]
for s in ["Waste collection", "Street lighting", "Parks", "Planning advice", "Housing repairs"]:
    r1.append(
        [
            C(s),
            C(str(rng.randint(50, 900))),
            C(str(rng.randint(40, 800))),
            C(f"{rng.uniform(1, 20):.1f}"),
        ]
    )
r2 = [
    [
        C("Ward", th=True),
        C("2023", th=True),
        C("2024", th=True),
        C("2025", th=True),
        C("Change", th=True),
    ]
]
for w in ["North", "South", "East", "West", "Central", "Riverside", "Hillcrest"]:
    a, b, c = (rng.randint(1000, 9000) for _ in range(3))
    r2.append([C(w), C(f"{a:,}"), C(f"{b:,}"), C(f"{c:,}"), C(f"{(c - a) / a * 100:+.1f}%")])
docs.append(
    (
        "s01-ruled-and-borderless",
        [
            ("h", "Service requests"),
            ("p", LOREM),
            ("t", r1, "grid"),
            ("p", LOREM),
            ("h", "Population by ward"),
            ("t", r2, "none"),
            ("p", LOREM),
        ],
    )
)


# s02: two-level headers and row groups, ruled; same shape with only top/bottom rules
def merged_rows():
    rows = [
        [
            C("Region", rs=2, th=True),
            C("District", rs=2, th=True),
            C("Budget", cs=2, th=True),
            C("Spent", cs=2, th=True),
        ],
        [C("2024", th=True), C("2025", th=True), C("2024", th=True), C("2025", th=True)],
    ]
    for region, districts in [
        ("Coastal", ["Bayview", "Harbor", "Dunes"]),
        ("Inland", ["Mill Creek", "Oakridge"]),
        ("Mountain", ["Summit", "Pine Hollow", "Granite"]),
    ]:
        for k, d in enumerate(districts):
            vals = [C(f"${rng.randint(10, 99)},{rng.randint(100, 999)}") for _ in range(4)]
            first = [C(region, rs=len(districts), th=True)] if k == 0 else []
            rows.append(first + [C(d, th=True)] + vals)
    return rows


docs.append(
    (
        "s02-merged-ruled",
        [("h", "Budget by district"), ("p", LOREM), ("t", merged_rows(), "grid"), ("p", LOREM)],
    )
)
docs.append(
    (
        "s03-merged-borderless",
        [("h", "Budget by district"), ("p", LOREM), ("t", merged_rows(), "rules"), ("p", LOREM)],
    )
)


# s04/s05: pictures in cells
def picture_rows():
    rows = [[C("Photo", th=True), C("Item", th=True), C("Price", th=True), C("In stock", th=True)]]
    for name, color, shape in [
        ("Red kettle", "#c0392b", "circle"),
        ("Blue lamp", "#2471a3", "tri"),
        ("Green chair", "#229954", "box"),
        ("Grey desk", "#7f8c8d", "box"),
        ("Gold clock", "#d4ac0d", "circle"),
    ]:
        rows.append(
            [
                C("", img=icon(name.replace(" ", "_"), color, shape)),
                C(name),
                C(f"${rng.randint(10, 300)}.{rng.randint(0, 99):02d}"),
                C(rng.choice(["Yes", "No", "Low"])),
            ]
        )
    return rows


docs.append(
    (
        "s04-pictures-ruled",
        [("h", "Catalogue"), ("p", LOREM), ("t", picture_rows(), "grid"), ("p", LOREM)],
    )
)
docs.append(
    (
        "s05-pictures-borderless",
        [("h", "Catalogue"), ("p", LOREM), ("t", picture_rows(), "none"), ("p", LOREM)],
    )
)

# s06: one table across pages
long = [
    [
        C("Permit", th=True),
        C("Address", th=True),
        C("Type", th=True),
        C("Issued", th=True),
        C("Fee", th=True),
    ]
]
streets = [
    "Elm St",
    "Maple Ave",
    "Cedar Rd",
    "Birch Ln",
    "Lake Dr",
    "Hill Rd",
    "Park Pl",
    "Main St",
]
for i in range(75):
    long.append(
        [
            C(f"P-{24000 + i}"),
            C(f"{rng.randint(1, 999)} {rng.choice(streets)}"),
            C(rng.choice(["Fence", "Deck", "Roof", "Garage", "Solar panels"])),
            C(f"2025-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}"),
            C(f"${rng.randint(50, 900)}"),
        ]
    )
docs.append(
    ("s06-multipage", [("h", "Permits issued"), ("p", LOREM), ("t", long, "grid"), ("p", LOREM)])
)

# s07: row headers, zebra shading, no lines
feat = [[C("", th=False), C("Basic", th=True), C("Standard", th=True), C("Premium", th=True)]]
for f in ["Monthly price", "Users", "Storage", "Phone support", "Training sessions", "Reports"]:
    feat.append(
        [C(f, th=True)]
        + [
            C(v)
            for v in (f"{rng.randint(1, 9)}", f"{rng.randint(10, 50)}", f"{rng.randint(60, 99)}")
        ]
    )
docs.append(
    (
        "s07-row-headers-zebra",
        [("h", "Plan comparison"), ("p", LOREM), ("t", feat, "zebra"), ("p", LOREM)],
    )
)

# s08: no table at all (false positive check): numbered list with aligned figures, two short blocks
docs.append(
    (
        "s08-no-table",
        [
            ("h", "Minutes"),
            ("p", LOREM * 3),
            ("p", "1. Apologies were received from two members."),
            ("p", "2. The minutes of the last meeting were approved."),
            ("p", "3. Budget: income $12,400; spending $11,950; balance $450."),
            ("p", LOREM * 4),
        ],
    )
)

# s09: long wrapped text cells and empty cells, ruled
notes = [[C("Date", th=True), C("Decision", th=True), C("Owner", th=True), C("Follow-up", th=True)]]
for k in range(6):
    notes.append(
        [
            C(f"2025-0{k + 1}-1{k}"),
            C(
                "Approve the revised playground layout after consultation with residents and the parks team "
                * (1 + k % 2)
            ),
            C(rng.choice(["J. Smith", "A. Patel", "M. Garcia", ""])),
            C(rng.choice(["Report back in March", "", "Publish on website"])),
        ]
    )
docs.append(
    (
        "s09-wrapped-and-empty",
        [("h", "Decisions log"), ("p", LOREM), ("t", notes, "grid"), ("p", LOREM)],
    )
)

for name, parts in docs:
    body = []
    for p in parts:
        if p[0] == "h":
            body.append(f"<h2>{html.escape(p[1])}</h2>")
        elif p[0] == "p":
            body.append(f"<p>{html.escape(p[1])}</p>")
        else:
            body.append(table_html(p[1], p[2]))
            gt.append({"file": f"{name}.pdf", "style": p[2], "rows": p[1]})
    (OUT / f"{name}.html").write_text(
        "<html><body style='font-family:Liberation Sans'>" + "\n".join(body) + "</body></html>"
    )
    untagged = 'pdf:writer_web_pdf_Export:{"UseTaggedPDF":{"type":"boolean","value":"false"}}'
    subprocess.run(
        [
            "soffice",
            "--headless",
            "--convert-to",
            untagged,
            "--outdir",
            str(OUT),
            str(OUT / f"{name}.html"),
        ],
        check=True,
        capture_output=True,
    )
    (OUT / f"{name}.html").unlink()
    if not (OUT / f"{name}.pdf").exists():
        raise SystemExit(f"no pdf for {name}")
for t in gt:  # the key records whether a cell holds a picture, not where it was made
    for row in t["rows"]:
        for c in row:
            c["img"] = bool(c["img"])
(OUT / "key.json").write_text(json.dumps(gt, indent=1))
for f in IMG.iterdir():
    f.unlink()
IMG.rmdir()
print(len(docs), "docs,", len(gt), "tables")
