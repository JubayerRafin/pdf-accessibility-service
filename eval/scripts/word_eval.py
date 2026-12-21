"""Measure Word (.docx) support (ADR 22).

Three parts:

- `labeled`: an answer-key set made here (seeded, 120 files): each file gets a known mix of
  problems and look-alikes that are not problems (bold labels on a form, a one-row layout
  table, a decorative picture, a first row of numbers). Scores the checks (per rule, by file)
  and the fixes (title, language, header rows, headings and their levels).
- `run`: public Word files from real bug reports and test suites (see `fetch`): every file is
  opened, checked and fixed (crashes, clear messages, findings, time); a fixed sample is turned
  into a tagged PDF with LibreOffice and checked with veraPDF (PDF/UA-1), against the same file
  converted without the fixes. Also: words kept (must be all) and pages that look the same.
- `fetch`: the public files, at pinned commits, into eval/datasets/word (not committed).

    engine/.venv/bin/python eval/scripts/word_eval.py fetch
    engine/.venv/bin/python eval/scripts/word_eval.py labeled
    engine/.venv/bin/python eval/scripts/word_eval.py run --verapdf eval/.cache/verapdf/verapdf
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import zipfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
DATA = ROOT / "eval" / "datasets" / "word"
MANIFEST = ROOT / "eval" / "word" / "manifest.json"
OUT = ROOT / "eval" / "results" / "word.json"

SOURCES = {
    # LibreOffice's Writer tests: Word files attached to real bug reports (MPL-2.0)
    "libreoffice": (
        "https://github.com/LibreOffice/core",
        "301df6c0473c63a30b5d923ac4f17d57b1edb5b2",
        ["sw/qa/extras/ooxmlexport/data", "sw/qa/extras/ooxmlimport/data",
         "sw/qa/extras/layout/data", "sw/qa/writerfilter/dmapper/data"],
    ),
    # Open XML SDK's test documents (MIT)
    "openxml-sdk": (
        "https://github.com/dotnet/Open-XML-SDK",
        "431ab05cf160248cc3885a4a766026d4f8243792",
        ["test/DocumentFormat.OpenXml.Tests.Assets/assets"],
    ),
}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ------------------------------------------------------------------------------- fetch


def fetch() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    rows = []
    for name, (url, commit, dirs) in SOURCES.items():
        dest = DATA / name
        if not (dest / ".git").exists():
            subprocess.run(
                ["git", "clone", "-q", "--filter=blob:none", "--no-checkout", "--depth", "1",
                 url, str(dest)],
                check=True,
            )
            subprocess.run(
                ["git", "-C", str(dest), "fetch", "-q", "--depth", "1", "origin", commit],
                check=True,
            )
            subprocess.run(
                ["git", "-C", str(dest), "sparse-checkout", "set", "--no-cone",
                 *[f"{d}/**/*.docx" for d in dirs]],
                check=True,
            )
            subprocess.run(["git", "-C", str(dest), "checkout", "-q", commit], check=True)
            subprocess.run(["git", "-C", str(dest), "read-tree", "-mu", commit], check=True)
        for f in sorted(dest.rglob("*.docx")):
            rows.append(
                {"source": name, "commit": commit, "path": str(f.relative_to(dest)), "sha256": sha(f)}
            )
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(rows, indent=1))
    print(f"{len(rows)} files listed in {MANIFEST.relative_to(ROOT)}")


# ------------------------------------------------------------------------------- labeled set

EN = (
    "The city council met on Tuesday to discuss the budget for the coming year and the plans for "
    "the new library. Members of the public were invited to speak about the parks, the roads and "
    "the services that matter to them."
)
ES = (
    "El consejo de la ciudad se reunió el martes para hablar del presupuesto del próximo año y de "
    "los planes para la nueva biblioteca. Los vecinos pudieron hablar de los parques y de las "
    "calles que son importantes para ellos."
)


def make_labeled(folder: Path, n: int = 120, seed: int = 20261221) -> list[dict]:
    from engine.tests.word_docs import link, make_docx, p, picture, table  # type: ignore

    rnd = random.Random(seed)
    files = []
    for i in range(n):
        lang_text = rnd.choice(["en", "en", "es"])
        text = EN if lang_text == "en" else ES
        truth: dict[str, bool] = {}
        key: dict[str, object] = {"text_lang": lang_text}
        parts: list[str] = []
        title = None if rnd.random() < 0.5 else "Plan for the year"
        truth["no_title"] = title is None
        lang = None if rnd.random() < 0.4 else ("en-US" if lang_text == "en" else "es-ES")
        truth["no_language"] = lang is None
        fake = rnd.random() < 0.5
        truth["fake_heading"] = fake
        if fake:
            parts.append(p("Annual Plan 2026", bold=True, size=36))
            key["fake_levels"] = [1]
        else:
            parts.append(p("Annual Plan 2026", style="Heading1"))
        parts.append(p(text))
        skip = rnd.random() < 0.3
        levels = [] if fake else [1]  # the real headings, in order
        if fake and rnd.random() < 0.5:
            parts.append(p("Spending by Area", bold=True, size=28))
            key["fake_levels"] = [1, 2]
        else:
            parts.append(p("Spending by Area", style="Heading3" if skip else "Heading2"))
            levels.append(3 if skip else 2)
        prev = 0
        truth["skipped_heading"] = False
        for lv in levels:  # a level more than one below the one before (or a first one below 1)
            truth["skipped_heading"] |= lv > prev + 1
            prev = lv
        parts.append(p(text))
        if rnd.random() < 0.5:  # look-alike: bold labels on a form
            parts += [p("Name", bold=True), p("Jane Doe"), p("Date", bold=True), p("May 1")]
        pics = rnd.randint(0, 2)
        missing = 0
        for k in range(pics):
            kind = rnd.choice(["missing", "alt", "decorative"])
            missing += kind == "missing"
            parts.append(
                picture(
                    rid=f"rIdImg{k + 1}",
                    n=k + 1,
                    alt="Map of the new library site" if kind == "alt" else "",
                    decorative=kind == "decorative",
                )
            )
        truth["missing_alt"] = missing > 0
        tkind = rnd.choice(["none", "header", "bold", "plain", "numbers", "layout"])
        rows = {
            "header": [["Item", "Cost"], ["Books", "1200"]],
            "bold": [["Item", "Cost"], ["Books", "1200"]],
            "plain": [["Item", "Cost"], ["Books", "1200"]],
            "numbers": [["2024", "2025"], ["1200", "1300"]],
            "layout": [["Logo", "City Hall, 1 Main Street"]],
        }
        if tkind != "none":
            parts.append(table(rows[tkind], header=tkind == "header", bold_first=tkind == "bold"))
        truth["table_no_header"] = tkind in ("bold", "plain", "numbers")
        key["table"] = tkind
        unclear = rnd.random() < 0.3
        parts.append(link("click here" if unclear else "the 2026 budget"))
        truth["unclear_link"] = unclear
        low = rnd.random() < 0.3
        parts.append(p("A note for readers.", color="BBBBBB" if low else "333333"))
        truth["low_contrast"] = low
        path = make_docx(folder / f"labeled-{i:03d}.docx", "".join(parts), title, lang, images=max(pics, 1))
        files.append({"file": path.name, "truth": truth, "key": key})
    return files


def labeled(args: argparse.Namespace) -> dict:
    from a11y_engine.word import check_word, open_word
    from a11y_engine.word.fix import fix_word
    from a11y_engine.word.model import read_doc

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        files = make_labeled(folder, args.n)
        per_rule: dict[str, Counter] = {}
        fixes = Counter()
        for f in files:
            path = folder / f["file"]
            found = set(check_word(path).by_rule())
            for rule, present in f["truth"].items():
                c = per_rule.setdefault(rule, Counter())
                hit = rule in found
                c["tp" if present and hit else "fn" if present else "fp" if hit else "tn"] += 1
            pkg = open_word(path)
            rep = fix_word(pkg, f["file"])
            doc = read_doc(pkg)
            k = f["key"]
            if f["truth"]["no_language"]:
                fixes["language_total"] += 1
                fixes["language_right"] += (doc.styles.default_lang or "").startswith(k["text_lang"])
            if f["truth"]["no_title"]:
                fixes["title_total"] += 1
                fixes["title_right"] += doc.title == "Annual Plan 2026"
            tables = doc.tables
            if tables:
                want = k["table"] in ("header", "bold", "plain")
                fixes["table_total"] += 1
                fixes["table_right"] += tables[0].header == want
                fixes["table_wrongly_marked"] += tables[0].header and not want
            if "fake_levels" in k:
                levels = [x.level for x in doc.paras if x.text in ("Annual Plan 2026", "Spending by Area")]
                fixes["headings_total"] += 1
                fixes["headings_right"] += levels == [1, 2]
            heads = [x.text for x in doc.paras if x.level]
            fixes["labels_made_headings"] += any(h in ("Name", "Date") for h in heads)
            after = set(rep.after.by_rule())
            fixes["skips_left"] += "skipped_heading" in after
    scores = {}
    for rule, c in sorted(per_rule.items()):
        tp, fp, fn = c["tp"], c["fp"], c["fn"]
        scores[rule] = {
            "files_with": tp + fn,
            "precision": round(tp / (tp + fp), 3) if tp + fp else None,
            "recall": round(tp / (tp + fn), 3) if tp + fn else None,
            **dict(c),
        }
    return {"files": len(files), "checks": scores, "fixes": dict(fixes)}


# ------------------------------------------------------------------------------- real files


def _texts(path: Path) -> list[str]:
    from lxml import etree

    from a11y_engine.word.package import NS, parse_xml

    with zipfile.ZipFile(path) as zf:
        main = "word/document.xml"
        root = parse_xml(zf.read(main))
    return [t.text or "" for t in root.iter(f"{{{NS['w']}}}t")] if root is not None else []


def one(path_str: str, work_str: str, convert: bool, verapdf: str) -> dict:
    from a11y_engine.verapdf import VeraPdfError, run_verapdf
    from a11y_engine.word import WordRejected, open_word
    from a11y_engine.word.convert import ConvertError, to_pdf
    from a11y_engine.word.fix import fix_word

    path, work = Path(path_str), Path(work_str)
    work.mkdir(parents=True, exist_ok=True)
    row: dict = {"file": path.name}
    t = time.perf_counter()
    try:
        pkg = open_word(path)
        rep = fix_word(pkg, path.name)
        fixed = work / "fixed.docx"
        pkg.save(fixed)
        open_word(fixed)
    except WordRejected as exc:
        row["outcome"] = f"message:{exc.code}"
        return row
    except Exception as exc:  # noqa: BLE001 - counted as a crash
        row["outcome"] = f"crash:{type(exc).__name__}"
        return row
    row["fix_s"] = round(time.perf_counter() - t, 3)
    row["outcome"] = "ok"
    row["before"] = rep.before.by_rule()
    row["after"] = rep.after.by_rule()
    row["fixed"] = len(rep.fixed())
    try:
        row["words_kept"] = _texts(path) == _texts(fixed)
    except Exception:  # noqa: BLE001
        row["words_kept"] = None
    if not convert:
        return row
    for label, src in (("plain", path), ("fixed", fixed)):
        t = time.perf_counter()
        try:
            pdf = to_pdf(src, work / label, timeout_s=180)
        except ConvertError as exc:
            row[f"{label}_pdf"] = f"failed:{exc.code}"
            continue
        row[f"{label}_convert_s"] = round(time.perf_counter() - t, 2)
        try:
            rep_v = run_verapdf(pdf, verapdf, 300)
            row[f"{label}_failed_rules"] = sorted(rep_v.failed_ids)
        except VeraPdfError as exc:
            row[f"{label}_verapdf"] = str(exc)
        row[f"{label}_pdf"] = str(pdf)
    if "plain_pdf" in row and "fixed_pdf" in row and not str(row["plain_pdf"]).startswith("failed"):
        row["pages_same"] = _same_pages(Path(row["plain_pdf"]), Path(row["fixed_pdf"]))
    shutil.rmtree(work, ignore_errors=True)
    for k in ("plain_pdf", "fixed_pdf"):
        if k in row and not str(row[k]).startswith("failed"):
            row[k] = "ok"
    return row


def _same_pages(a: Path, b: Path) -> bool | None:
    import pypdfium2 as pdfium

    try:
        da, db = pdfium.PdfDocument(str(a)), pdfium.PdfDocument(str(b))
    except Exception:  # noqa: BLE001
        return None
    try:
        if len(da) != len(db):
            return False
        for i in range(len(da)):
            ia = da[i].render(scale=0.75).to_pil().tobytes()
            ib = db[i].render(scale=0.75).to_pil().tobytes()
            if ia != ib:
                return False
        return True
    finally:
        da.close()
        db.close()


def run(args: argparse.Namespace) -> dict:
    rows = json.loads(MANIFEST.read_text())
    paths = [DATA / r["source"] / r["path"] for r in rows]
    paths = [p for p in paths if p.is_file()]
    # the converted sample: every Nth file by hash, so it is the same on every machine
    ordered = sorted(paths, key=lambda p: hashlib.sha256(p.name.encode()).hexdigest())
    sample = set(ordered[: args.sample])
    tmp = Path(tempfile.mkdtemp(prefix="word-eval-"))
    out = []
    t0 = time.perf_counter()
    with ProcessPoolExecutor(args.jobs) as ex:
        futs = [
            ex.submit(one, str(p), str(tmp / f"{i:05d}"), p in sample, args.verapdf)
            for i, p in enumerate(paths)
        ]
        for p, f in zip(paths, futs, strict=True):
            r = f.result()
            r["source"] = p.relative_to(DATA).parts[0]
            out.append(r)
    shutil.rmtree(tmp, ignore_errors=True)
    outcomes = Counter(r["outcome"].split(":")[0] for r in out)
    messages = Counter(r["outcome"] for r in out if r["outcome"].startswith("message"))
    crashes = [r for r in out if r["outcome"].startswith("crash")]
    ok = [r for r in out if r["outcome"] == "ok"]
    before = Counter()
    after = Counter()
    files_before = Counter()
    files_after = Counter()
    for r in ok:
        before.update(r["before"])
        after.update(r["after"])
        files_before.update(set(r["before"]))
        files_after.update(set(r["after"]))
    conv = [r for r in ok if "plain_pdf" in r]

    def clean(label: str) -> int:
        return sum(1 for r in conv if f"{label}_failed_rules" in r and not r[f"{label}_failed_rules"])

    rule_files = {
        label: Counter(rule for r in conv for rule in r.get(f"{label}_failed_rules", []))
        for label in ("plain", "fixed")
    }
    summary = {
        "files": len(out),
        "by_source": dict(Counter(r["source"] for r in out)),
        "outcomes": dict(outcomes),
        "messages": dict(messages),
        "crashes": [(r["file"], r["outcome"]) for r in crashes],
        "words_kept": sum(1 for r in ok if r.get("words_kept")),
        "words_changed": [r["file"] for r in ok if r.get("words_kept") is False],
        "fix_seconds_median": round(statistics.median(r["fix_s"] for r in ok), 3) if ok else None,
        "fix_seconds_max": max((r["fix_s"] for r in ok), default=None),
        "findings_before": dict(before.most_common()),
        "findings_after": dict(after.most_common()),
        "files_with_rule_before": dict(files_before.most_common()),
        "files_with_rule_after": dict(files_after.most_common()),
        "errors_before_files": sum(
            1 for r in ok if any(k in ERRORS for k in r["before"])
        ),
        "errors_after_files": sum(1 for r in ok if any(k in ERRORS for k in r["after"])),
        "converted": {
            "sample": len(conv),
            "plain_converted": sum(1 for r in conv if r.get("plain_pdf") == "ok"),
            "fixed_converted": sum(1 for r in conv if r.get("fixed_pdf") == "ok"),
            "plain_verapdf_clean": clean("plain"),
            "fixed_verapdf_clean": clean("fixed"),
            "plain_rules_failing": dict(rule_files["plain"].most_common()),
            "fixed_rules_failing": dict(rule_files["fixed"].most_common()),
            "pages_same": sum(1 for r in conv if r.get("pages_same") is True),
            "pages_differ": [r["file"] for r in conv if r.get("pages_same") is False],
            "convert_seconds_median": round(
                statistics.median(r["fixed_convert_s"] for r in conv if "fixed_convert_s" in r), 2
            )
            if conv
            else None,
        },
        "seconds": round(time.perf_counter() - t0, 1),
    }
    return {"summary": summary, "files": out}


ERRORS = {"missing_alt", "table_no_header", "no_title", "no_language", "control_no_title"}


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("fetch")
    lab = sub.add_parser("labeled")
    lab.add_argument("--n", type=int, default=120)
    r = sub.add_parser("run")
    r.add_argument("--verapdf", default="verapdf")
    r.add_argument("--sample", type=int, default=200)
    r.add_argument("--jobs", type=int, default=4)
    args = ap.parse_args()
    if args.cmd == "fetch":
        fetch()
        return
    old = json.loads(OUT.read_text()) if OUT.exists() else {}
    if args.cmd == "labeled":
        old["labeled"] = labeled(args)
        print(json.dumps(old["labeled"], indent=1))
    else:
        res = run(args)
        old["real"] = res["summary"]
        (ROOT / "eval" / "results" / "word-files.json").write_text(json.dumps(res["files"], indent=1))
        print(json.dumps(res["summary"], indent=1))
    old["at"] = datetime.now(UTC).isoformat(timespec="seconds")
    OUT.write_text(json.dumps(old, indent=1) + "\n")


if __name__ == "__main__":
    main()
