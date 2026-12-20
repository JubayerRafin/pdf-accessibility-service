"""The fillable-forms test set: real public forms, fetched at pinned commits, never committed.

    engine/.venv/bin/python eval/scripts/forms_set.py fetch    # about 15 MB, into eval/datasets/forms

Sources (see docs/forms.md):

* US federal forms (Department of Veterans Affairs and Office of Personnel Management, standard
  forms): public domain under 17 U.S.C. 105. The agencies' own sites can't be reached from the
  build machine, so they come from a public GitHub copy, pinned, and are checked by SHA-256.
* pdf.js test files (Apache-2.0 repository; files from bug reports, used for measurement only).
* pdf-lib test files (MIT).
* py-pdf sample files and qpdf test files, from the wide test set (`eval/scripts/corpus.py`).

"Untagged copies" of six tagged federal forms are made here by removing their tags and their
tooltips (`--detag`): real government layouts where the answer is known, because a person
checked every field's visible label (eval/forms/key.json).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pikepdf
from pikepdf import Array, Dictionary

ROOT = Path(__file__).resolve().parents[2]
DEST = ROOT / "eval" / "datasets" / "forms"
MANIFEST = ROOT / "eval" / "forms" / "manifest.json"
CORPUS = ROOT / "eval" / "datasets" / "corpus"

sys.path.insert(0, str(ROOT / "engine" / "src"))


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _sparse(repo: str, commit: str, paths: list[str], into: Path) -> None:
    tmp = Path(tempfile.mkdtemp(prefix="forms-src-"))
    try:
        subprocess.run(["git", "-C", str(tmp), "init", "-q"], check=True)
        subprocess.run(["git", "-C", str(tmp), "remote", "add", "origin", repo], check=True)
        subprocess.run(
            ["git", "-C", str(tmp), "sparse-checkout", "set", "--no-cone", *paths], check=True
        )
        subprocess.run(
            ["git", "-C", str(tmp), "fetch", "-q", "--depth", "1", "--filter=blob:none",
             "origin", commit],
            check=True,
        )  # fmt: skip
        subprocess.run(["git", "-C", str(tmp), "checkout", "-q", "FETCH_HEAD"], check=True)
        for p in paths:
            src = tmp / p
            into.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, into / src.name)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def detag(src: Path, dst: Path) -> None:
    """Remove the tags and every field tooltip: an untagged form with a real layout."""
    from a11y_engine.structure.retag import strip_tags

    tmp = dst.with_suffix(".tmp.pdf")
    strip_tags(src, tmp)
    with pikepdf.open(tmp) as pdf:
        for key in ("/StructTreeRoot", "/MarkInfo"):
            if key in pdf.Root:
                del pdf.Root[key]
        for page in pdf.pages:
            if "/StructParents" in page.obj:
                del page.obj["/StructParents"]
            for a in page.obj.get("/Annots", []) or []:
                if isinstance(a, Dictionary) and "/StructParent" in a:
                    del a["/StructParent"]
        form = pdf.Root.get("/AcroForm")
        stack = list(form.Fields) if isinstance(form, Dictionary) else []
        seen: set[tuple[int, int]] = set()
        while stack:
            f = stack.pop()
            if not isinstance(f, Dictionary) or (f.is_indirect and f.objgen in seen):
                continue
            if f.is_indirect:
                seen.add(f.objgen)
            if "/TU" in f:
                del f["/TU"]
            kids = f.get("/Kids")
            if isinstance(kids, Array):
                stack.extend(kids)
        pdf.save(dst)
    tmp.unlink()


def fetch() -> None:
    m = json.loads(MANIFEST.read_text())
    for src in m["sources"]:
        if src["name"] == "corpus":
            continue
        files = [f for f in m["files"] if f["source"] == src["name"]]
        missing = [f for f in files if not (DEST / src["name"] / f["file"]).exists()]
        if missing:
            print(f"{src['name']}: fetching {len(missing)} file(s)")
            _sparse(
                src["repo"], src["commit"], [src["dir"] + f["file"] for f in missing],
                DEST / src["name"],
            )  # fmt: skip
    for f in m["files"]:
        if f["source"] == "corpus":
            hits = list(CORPUS.rglob(f["file"]))
            if not hits:
                print(f"corpus file {f['file']} missing: run eval/scripts/corpus.py fetch")
                continue
            (DEST / "corpus").mkdir(parents=True, exist_ok=True)
            shutil.copyfile(hits[0], DEST / "corpus" / f["file"])
    bad = 0
    for f in m["files"]:
        p = DEST / f["source"] / f["file"]
        if not p.exists() or sha256(p) != f["sha256"]:
            print(f"checksum mismatch or missing: {f['source']}/{f['file']}")
            bad += 1
    for f in m["files"]:
        if f.get("detag"):
            out = DEST / "detagged" / f["file"]
            out.parent.mkdir(parents=True, exist_ok=True)
            detag(DEST / f["source"] / f["file"], out)
    print(f"{len(m['files'])} file(s) in {DEST}, {bad} problem(s)")
    if bad:
        raise SystemExit(1)


def files(kind: str = "all") -> list[tuple[str, Path, dict[str, object]]]:
    """(set name, path, manifest entry) for the evaluation."""
    m = json.loads(MANIFEST.read_text())
    out = []
    for f in m["files"]:
        out.append((f["source"], DEST / f["source"] / f["file"], f))
        if f.get("detag"):
            out.append(("detagged", DEST / "detagged" / f["file"], f))
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch"])
    ap.parse_args()
    fetch()
