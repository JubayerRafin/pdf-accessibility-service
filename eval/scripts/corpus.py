"""The wide test set: public PDFs from many producers plus variants made from them.

  python eval/scripts/corpus.py fetch      # download the public files at pinned commits
  python eval/scripts/corpus.py generate   # make encrypted, compressed, damaged... variants
  python eval/scripts/corpus.py manifest   # rewrite eval/corpus/manifest.json (commit it)
  python eval/scripts/corpus.py verify     # check every downloaded file against the manifest
  python eval/scripts/corpus.py all        # fetch + generate (what CI runs)

Files land in eval/datasets/corpus/ (git-ignored). eval/corpus/manifest.json lists every file
with its source, license and SHA-256 (generated variants carry their recipe instead, because
encryption uses random salts). Run "generate" with the engine's Python, which has pikepdf.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import random
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "eval/datasets/corpus"
SEEDS = ROOT / "eval/corpus/seeds"
MANIFEST = ROOT / "eval/corpus/manifest.json"


@dataclass
class Source:
    name: str
    repo: str
    commit: str
    license: str
    license_url: str
    include: list[str]
    exclude: list[str] = field(default_factory=list)
    note: str = ""


SOURCES = [
    Source(
        "verapdf-corpus",
        "https://github.com/veraPDF/veraPDF-corpus.git",
        "bb75f4f0073d9350dfd058c0162a367e6fadf25e",
        "CC-BY-4.0",
        "https://creativecommons.org/licenses/by/4.0/",
        ["PDF_UA-1/*", "PDF_UA-2/*", "PDF_A-1b/6.1 File structure/*", "PDF_A-2b/6.1 File structure/*"],
        note="veraPDF consortium test files: tagged PDF/UA cases and file-structure edge cases.",
    ),
    Source(
        "py-pdf-sample-files",
        "https://github.com/py-pdf/sample-files.git",
        "ef81aaf7595f8662f063375a9cd5cb6671ffb295",
        "CC-BY-SA-4.0",
        "https://creativecommons.org/licenses/by-sa/4.0/",
        ["*"],
        note="pypdf project samples from many producers (Word, Google Docs, LaTeX, scanners, encrypted).",
    ),
    Source(
        "pdf20examples",
        "https://github.com/pdf-association/pdf20examples.git",
        "c20f2c17bfcc4baab7cfe62e70fae64caf14d5fa",
        "CC-BY-SA-4.0",
        "https://creativecommons.org/licenses/by-sa/4.0/",
        ["*"],
        note="PDF Association PDF 2.0 example files.",
    ),
    Source(
        "qpdf-tests",
        "https://github.com/qpdf/qpdf.git",
        "004d625cca66c7686d732b153e8f116c84753b02",
        "Apache-2.0",
        "https://www.apache.org/licenses/LICENSE-2.0",
        ["qpdf/qtest/qpdf/*"],
        exclude=["*out*.pdf", "*-out-*.pdf"],
        note="qpdf's test inputs: damaged files, odd cross-reference tables, all encryption kinds.",
    ),
    Source(
        "usgpo-innovation",
        "https://github.com/usgpo/innovation.git",
        "f62ac265b1454ac954d076718a3212a67cc5daeb",
        "Public domain (17 U.S.C. 105) and CC0-1.0",
        "https://creativecommons.org/publicdomain/zero/1.0/",
        ["resources/*"],
        exclude=["resources/LDTC2019/*", "resources/PublicAPIPresentation*"],
        note="US Government Publishing Office and House Clerk documents (InDesign, Word, PowerPoint).",
    ),
    Source(
        "usgpo-innovation-ldtc",
        "https://github.com/usgpo/innovation.git",
        "f62ac265b1454ac954d076718a3212a67cc5daeb",
        "Public domain (17 U.S.C. 105) and CC0-1.0",
        "https://creativecommons.org/publicdomain/zero/1.0/",
        ["resources/LDTC2019/2019-LDTC-Report.pdf"],
        note="The showcase file that first exposed the encrypted object stream gap.",
    ),
]


def run(*args: str, cwd: Path | None = None) -> str:
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True).stdout


def matches(path: str, src: Source) -> bool:
    if not path.lower().endswith(".pdf"):
        return False
    if not any(fnmatch.fnmatch(path, g) for g in src.include):
        return False
    return not any(fnmatch.fnmatch(path, g) or fnmatch.fnmatch(Path(path).name, g) for g in src.exclude)


def fetch() -> None:
    for src in SOURCES:
        dest = DATA / src.name
        if (dest / ".fetched").exists() and (dest / ".fetched").read_text().strip() == src.commit:
            print(f"{src.name}: already at {src.commit[:10]}")
            continue
        dest.mkdir(parents=True, exist_ok=True)
        if not (dest / ".git").exists():
            run("git", "init", "-q", cwd=dest)
            run("git", "remote", "add", "origin", src.repo, cwd=dest)
        run("git", "fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", src.commit, cwd=dest)
        paths = [p for p in run("git", "ls-tree", "-r", "--name-only", "FETCH_HEAD", cwd=dest).splitlines()
                 if matches(p, src)]
        for i in range(0, len(paths), 200):
            run("git", "-c", "advice.detachedHead=false", "checkout", "-q", "FETCH_HEAD", "--", *paths[i:i + 200],
                cwd=dest)
        (dest / ".fetched").write_text(src.commit + "\n")
        print(f"{src.name}: {len(paths)} files at {src.commit[:10]}")


# ---------------------------------------------------------------------------------------------
# Generated variants

def _pikepdf():
    try:
        import pikepdf
    except ImportError:  # pragma: no cover - message for people running it with the wrong Python
        sys.exit("generate needs pikepdf: run it with engine/.venv/bin/python")
    return pikepdf


def append_update(data: bytes, title: str) -> bytes:
    """An incremental update, as a viewer saving a small edit appends one: a new Info object, a
    classic xref section and a trailer that points back with /Prev."""
    m = re.findall(rb"startxref\s+(\d+)", data)
    prev = int(m[-1])
    size_m = re.findall(rb"/Size\s+(\d+)", data)
    size = max(int(s) for s in size_m)
    root_m = re.findall(rb"/Root\s+(\d+\s+\d+\s+R)", data)
    body = data if data.endswith(b"\n") else data + b"\n"
    off = len(body)
    obj = f"{size} 0 obj\n<< /Title ({title}) /Producer (incremental update) >>\nendobj\n".encode()
    xref_off = off + len(obj)
    xref = f"xref\n{size} 1\n{off:010d} 00000 n \n".encode()
    trailer = (f"trailer\n<< /Size {size + 1} /Root {root_m[-1].decode()} /Info {size} 0 R /Prev {prev} >>\n"
               f"startxref\n{xref_off}\n%%EOF\n").encode()
    return body + obj + xref + trailer


def generate() -> list[dict]:
    pikepdf = _pikepdf()
    out_dir = DATA / "generated"
    out_dir.mkdir(parents=True, exist_ok=True)
    rnd = random.Random(20261220)
    made: list[dict] = []

    def save(name: str, recipe: str, kinds: list[str], expect: str, data: bytes | None = None,
             pdf=None, **kw) -> None:
        p = out_dir / name
        if data is not None:
            p.write_bytes(data)
        else:
            pdf.save(p, **kw)
        made.append({"path": str(p.relative_to(DATA)), "recipe": recipe, "kinds": kinds, "expect": expect})

    bases = sorted(SEEDS.glob("*.pdf"))
    gpo = DATA / "usgpo-innovation/resources/reports/Clerk-Initial-Unique-ID.pdf"
    if gpo.exists():
        bases.append(gpo)
    perms_off = pikepdf.Permissions(accessibility=False, extract=False)
    om = pikepdf.ObjectStreamMode
    for b in bases:
        stem = b.stem
        src = b.name
        with pikepdf.open(b) as pdf:
            save(f"{stem}--objstm.pdf", f"{src}: cross-reference and object streams", ["objstm", "xref-stream"],
                 "read", pdf=pdf, object_stream_mode=om.generate)
        with pikepdf.open(b) as pdf:
            save(f"{stem}--linearized.pdf", f"{src}: linearized (fast web view)", ["linearized"], "read",
                 pdf=pdf, linearize=True)
        with pikepdf.open(b) as pdf:
            save(f"{stem}--pdf13.pdf", f"{src}: header forced to PDF 1.3", ["version-1.3"], "read", pdf=pdf,
                 force_version="1.3", object_stream_mode=om.disable)
        with pikepdf.open(b) as pdf:
            save(f"{stem}--pdf20.pdf", f"{src}: header forced to PDF 2.0", ["version-2.0"], "read", pdf=pdf,
                 force_version="2.0")
        save(f"{stem}--incremental.pdf", f"{src}: one incremental update appended", ["incremental"], "read",
             data=append_update(b.read_bytes(), "Updated title"))
        for tag, enc, objstm in [
            ("rc4-40", dict(R=2, metadata=False, aes=False), False),
            ("rc4-128-objstm", dict(R=3, metadata=False, aes=False), True),
            ("aes128", dict(R=4, aes=True), False),
            ("aes256-objstm", dict(R=6), True),
        ]:
            with pikepdf.open(b) as pdf:
                save(f"{stem}--owner-{tag}.pdf", f"{src}: encrypted {tag}, owner password only (opens freely)",
                     ["encrypted", "owner-password"] + (["objstm"] if objstm else []), "read", pdf=pdf,
                     encryption=pikepdf.Encryption(owner="owner", user="", **enc),
                     object_stream_mode=om.generate if objstm else om.preserve)
        with pikepdf.open(b) as pdf:
            # qpdf keeps the accessibility bit on for 128-bit and stronger encryption, as PDF 2.0
            # asks; veraPDF's 7.16 test files cover a file that really blocks screen readers.
            save(f"{stem}--restricted.pdf", f"{src}: encrypted, copying and assembly turned off",
                 ["encrypted", "permissions"], "read", pdf=pdf,
                 encryption=pikepdf.Encryption(owner="owner", user="", R=4, aes=True, allow=perms_off))
        with pikepdf.open(b) as pdf:
            save(f"{stem}--user-password.pdf", f"{src}: needs a password to open", ["encrypted", "user-password"],
                 "message:password", pdf=pdf, encryption=pikepdf.Encryption(owner="owner", user="open", R=6))
        raw = b.read_bytes()
        cut = int(len(raw) * 0.85)
        save(f"{stem}--truncated.pdf", f"{src}: last 15% of the bytes cut off (interrupted download)",
             ["damaged"], "any", data=raw[:cut])
        save(f"{stem}--bad-startxref.pdf", f"{src}: startxref points to the wrong place", ["damaged"], "read",
             data=re.sub(rb"startxref\s+\d+", b"startxref\n999999", raw))
        save(f"{stem}--leading-junk.pdf", f"{src}: 600 bytes of junk before the header", ["damaged"], "read",
             data=bytes(rnd.randrange(32, 127) for _ in range(600)) + b"\n" + raw)
        save(f"{stem}--no-xref.pdf", f"{src}: cross-reference table and trailer wiped", ["damaged"], "any",
             data=re.sub(rb"(xref|startxref)\b", b"    ", raw))

    # Very large files: many pages, and one over the 100 MB limit.
    big_base = SEEDS / "libreoffice-writer-tagged-en.pdf"
    with pikepdf.open(big_base) as pdf:
        page = pdf.pages[0]
        for _ in range(1499):
            pdf.pages.append(page)
        save("many-pages-1500.pdf", f"{big_base.name}: one page repeated to 1,500 pages", ["large", "many-pages"],
             "read", pdf=pdf)
    with pikepdf.open(big_base) as pdf:
        blob = pikepdf.Stream(pdf, bytes(rnd.getrandbits(8) for _ in range(1024)) * (101 * 1024))
        pdf.Root.BigAttachment = pdf.make_indirect(blob)
        save("over-100mb.pdf", f"{big_base.name}: 101 MB of extra data, above the checker's limit",
             ["large", "too-large"], "message:too_large", pdf=pdf, compress_streams=False)
    (out_dir / "generated.json").write_text(json.dumps(made, indent=1) + "\n")
    print(f"generated {len(made)} files")
    return made


# ---------------------------------------------------------------------------------------------
# Manifest

def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def file_id(rel: str) -> str:
    return hashlib.sha1(rel.encode()).hexdigest()[:16]


def manifest() -> None:
    files = []
    for src in SOURCES:
        dest = DATA / src.name
        for p in sorted(dest.rglob("*")):
            if p.is_file() and p.suffix.lower() == ".pdf" and ".git" not in p.parts:
                rel = str(p.relative_to(DATA))
                files.append({"id": file_id(rel), "path": rel, "source": src.name, "license": src.license,
                              "sha256": sha256(p), "bytes": p.stat().st_size, "expect": "any"})
    seeds_meta = json.loads((SEEDS / "seeds.json").read_text(encoding="utf-8"))
    for p in sorted(SEEDS.glob("*.pdf")):
        rel = "seeds/" + p.name
        files.append({"id": file_id(rel), "path": rel, "source": "seeds", "license": "MIT (this repository)",
                      "sha256": sha256(p), "bytes": p.stat().st_size, "expect": "read",
                      "recipe": seeds_meta.get(p.name, "")})
    gen = json.loads((DATA / "generated/generated.json").read_text())
    for g in gen:
        files.append({"id": file_id(g["path"]), "path": g["path"], "source": "generated",
                      "license": "Derived from the file named in the recipe; same license", **g})
    out = {
        "about": "Wide test set for the browser checker. See docs/corpus.md.",
        "sources": [
            {"name": s.name, "repo": s.repo, "commit": s.commit, "license": s.license,
             "license_url": s.license_url, "note": s.note} for s in SOURCES
        ] + [
            {"name": "seeds", "repo": "this repository (eval/corpus/seeds)", "license": "MIT",
             "note": "Made by eval/scripts/make_corpus_seeds.py: LibreOffice, ReportLab, scans; English and Korean."},
            {"name": "generated", "repo": "made by eval/scripts/corpus.py generate",
             "license": "Same as the file each variant is made from",
             "note": "Encrypted, compressed, linearized, updated, damaged and very large variants."},
        ],
        "files": files,
    }
    MANIFEST.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"manifest: {len(files)} files")


def verify() -> int:
    """Every fetched or seed file must match the SHA-256 in the manifest."""
    bad = 0
    for f in json.loads(MANIFEST.read_text(encoding="utf-8"))["files"]:
        if "sha256" not in f:
            continue
        p = DATA / f["path"]
        if not p.exists():
            print(f"missing: {f['path']}")
            bad += 1
        elif sha256(p) != f["sha256"]:
            print(f"changed: {f['path']}")
            bad += 1
    print("verify:", "OK" if not bad else f"{bad} problem(s)")
    return 1 if bad else 0


def main() -> int:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "all"
    if cmd in ("fetch", "all"):
        fetch()
    if cmd in ("generate", "all"):
        generate()
    if cmd == "manifest":
        manifest()
    # Seeds are read in place; link them so every manifest path is relative to DATA.
    link = DATA / "seeds"
    if not link.exists():
        DATA.mkdir(parents=True, exist_ok=True)
        link.symlink_to(SEEDS)
    if cmd == "verify":
        return verify()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
