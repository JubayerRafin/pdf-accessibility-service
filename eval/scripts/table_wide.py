"""Tables on the wide test set: a seeded random sample of files, first 3 readable pages of each, an
untagged copy for tagged files. Records errors, tables found, which reader ran, time and memory.

  engine/.venv/bin/python eval/scripts/table_wide.py eval/datasets/corpus eval/results/tables-wide.json 300

Files a PDF reader can't open (password, damaged) fail in the page reader here; the engine's intake
turns those away before tables are looked for.
"""
import sys, json, time, tempfile, resource, signal
from pathlib import Path
import pikepdf
from a11y_engine.structure.content import read_pages
from a11y_engine.structure.layout import analyse
from a11y_engine.structure.retag import strip_tags
from a11y_engine.tables.find import find_tables, MIN_CHARS
root = Path(sys.argv[1]); out = []; tmp = Path(tempfile.mkdtemp())
import random
files = sorted(root.rglob("*.pdf"))
random.Random(20261220).shuffle(files)
files = files[:int(sys.argv[3])]
class TO(Exception): pass
def alarm(*a): raise TO()
signal.signal(signal.SIGALRM, alarm)
for i, f in enumerate(files):
    rec = {"file": str(f.relative_to(root))}
    t0 = time.perf_counter()
    signal.alarm(120)
    try:
        src = f
        try:
            with pikepdf.open(f) as pdf:
                tagged = "/StructTreeRoot" in pdf.Root
                n = len(pdf.pages)
            if n > 60:
                rec["skipped"] = f"{n} pages"
                out.append(rec)
                signal.alarm(0)
                continue
            if tagged:
                src = tmp / f"x{i}.pdf"; strip_tags(f, src)
        except Exception as e:
            rec["open"] = type(e).__name__
        pages = read_pages(src)
        use = [p for p in pages if p.supported and not p.rotate and len(p.chars) >= MIN_CHARS][:3]
        rec["pages"] = len(use)
        if use:
            found = find_tables(src, use, threads=3)
            plan = analyse(pages, found)
            rec.update(detector=found.detector, fallback=found.fallback, regions=found.count(),
                       tables=sum(1 for b in plan.blocks() if b.role == "table"),
                       review=sum(1 for b in plan.blocks() if b.role == "table" and b.needs_review),
                       table_seconds=round(sum(p.seconds for p in found.pages.values()), 2))
    except TO:
        rec["error"] = "timeout 120 s"
    except Exception as e:
        rec["error"] = f"{type(e).__name__}: {str(e)[:120]}"
    finally:
        signal.alarm(0)
    rec["seconds"] = round(time.perf_counter() - t0, 2)
    out.append(rec)
    if i % 50 == 0:
        json.dump({"files": out, "peak_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024}, open(sys.argv[2], "w"))
json.dump({"files": out, "peak_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024}, open(sys.argv[2], "w"))
print("done", len(out))
