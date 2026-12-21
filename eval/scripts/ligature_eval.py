"""Measure the Calibri ligature fix: words read with "Ɵ", "Ʃ", "Ō", "Ň" or "ī" before and after,
and every word the fix makes that the file didn't hold before, for a person to check.

    cd engine && uv run python ../eval/scripts/ligature_eval.py DIR > ../eval/results/ligatures.json
"""

import json
import re
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

import pypdfium2 as pdfium

from a11y_engine.pdf.fonts import fix_fonts


def text(path, n=60):
    d = pdfium.PdfDocument(str(path))
    try:
        return "\n".join(d[i].get_textpage().get_text_range() for i in range(min(len(d), n)))
    finally:
        d.close()


OUT = Path(tempfile.mkdtemp()) / "out.pdf"
odd = re.compile(r"[\u019f\u01a9\u014c\u0147\u012b]")
files = sorted(Path(sys.argv[1]).rglob("*.pdf"))
out = {
    "files": len(files),
    "fixed": 0,
    "fonts": 0,
    "by_ligature": Counter(),
    "odd_before": 0,
    "odd_after": 0,
    "changed_words": Counter(),
    "errors": 0,
}
t0 = time.time()
for f in files:
    try:
        r = fix_fonts(f, OUT)
    except Exception:
        out["errors"] += 1
        continue
    if not r.ligatures_mapped:
        continue
    out["fixed"] += 1
    out["fonts"] += len(r.ligatures_mapped)
    for m in r.ligatures_mapped:
        for lig in m.split(": ")[1].split(", "):
            out["by_ligature"][lig] += 1
    b, a = text(f), text(OUT)
    ob = [w for w in re.findall(r"\w+", b) if odd.search(w)]
    oa = [w for w in re.findall(r"\w+", a) if odd.search(w)]
    out["odd_before"] += len(ob)
    out["odd_after"] += len(oa)
    for w in set(re.findall(r"\w+", a)) - set(re.findall(r"\w+", b)):
        out["changed_words"][w.lower()] += 1
out["seconds"] = round(time.time() - t0, 1)
words = out.pop("changed_words")
out["distinct_new_words"] = len(words)
out["new_words"] = sorted(words)
print(json.dumps(out, indent=1, default=dict))
