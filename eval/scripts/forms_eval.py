"""Evaluate fillable forms: names, form tags, tab order, and that every form still works.

Runs the whole pipeline (without Claude) on the forms test set (eval/forms/manifest.json, fetched
with eval/scripts/forms_set.py) and records, per file:

- veraPDF PDF/UA-1 form rules before and after: 7.18.1-3 (every field has a name), 7.18.3-1
  (tab order follows the structure), 7.18.4-1 (every widget in a Form tag), 7.18.4-2 (one widget
  per Form tag), and every rule that newly fails;
- names against the hand-checked key (eval/forms/key.json): right, wrong, or sent to the
  reviewer; a wrong name the engine was sure of is the number that matters most;
- pages changed: drawing operators, text, and rendered pixels (forms drawn) of every page;
- the form still works: every field's type, flags, value, default, options, actions and
  appearance streams are unchanged (only the name, TU, and the tags may differ), and filling every
  field with pypdf gives the same values in the original and the output.

    engine/.venv/bin/python eval/scripts/forms_set.py fetch
    engine/.venv/bin/python eval/scripts/forms_eval.py --verapdf eval/.cache/verapdf/verapdf
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import shutil
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "engine" / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

FORM_RULES = ("7.18.1-3", "7.18.3-1", "7.18.4-1", "7.18.4-2", "7.18.1-1", "7.18.1-2")
# the name (TU) and the tag tree links change on purpose; a text map (ToUnicode) added to a font
# by the font step changes no drawing and no value
_IGNORED_FIELD_KEYS = {"/TU", "/StructParent", "/Parent", "/Kids", "/P", "/ToUnicode"}


def norm(text: str) -> str:
    t = re.sub(r"\(\d+ of \d+\)$", "", text.strip())  # a number added to tell twins apart
    t = re.sub(r"\(required\)$", "", t.strip())
    t = re.sub(r"[^\w]+", " ", t.lower(), flags=re.UNICODE)
    return " ".join(t.split())


def matches(label: str, accepted: list[str]) -> bool:
    """Right when the words agree (punctuation and case aside), allowing a small difference
    such as a dropped "(optional)" or a numbering prefix: token F1 of 0.85 or more."""
    a = norm(label).split()
    if not a:
        return False
    for alt in accepted:
        b = norm(alt).split()
        if a == b:
            return True
        common = sum((Counter(a) & Counter(b)).values())
        if common and 2 * common / (len(a) + len(b)) >= 0.85:
            return True
    return False


def _keys(refs: list[Any]) -> list[str]:
    cnt = Counter(r.info.name for r in refs)
    seen: Counter[str] = Counter()
    out = []
    for r in refs:
        seen[r.info.name] += 1
        n = r.info.name
        out.append(n if cnt[n] == 1 else f"{n}#{seen[n]}")
    return out


def _snapshot(path: Path) -> dict[str, Any]:
    """Everything that makes a form work, by field: what must not change."""
    import pikepdf

    from a11y_engine.forms.fields import read_fields

    def dump(obj: Any, depth: int = 0) -> Any:
        if depth > 6:
            return "..."
        if isinstance(obj, pikepdf.Stream):
            try:
                data = obj.read_bytes()
            except pikepdf.PdfError:  # a filter pikepdf can't decode: compare the raw bytes
                data = obj.read_raw_bytes()
            return "stream:" + hashlib.sha256(data).hexdigest()[:16]
        if isinstance(obj, pikepdf.Dictionary):
            return {
                str(k): dump(v, depth + 1)
                for k, v in sorted(obj.items())
                if str(k) not in _IGNORED_FIELD_KEYS
            }
        if isinstance(obj, pikepdf.Array):
            return [dump(v, depth + 1) for v in obj]
        return str(obj)

    out: dict[str, Any] = {}
    with pikepdf.open(path) as pdf:
        refs = read_fields(pdf)
        for key, r in zip(_keys(refs), refs, strict=True):
            out[key] = {
                "field": dump(r.field),
                "widgets": [dump(w) for _, w in r.widgets],
            }
        form = pdf.Root.get("/AcroForm")
        if isinstance(form, pikepdf.Dictionary):
            out["/AcroForm"] = {
                k: dump(form.get(k))
                for k in ("/CO", "/DA", "/DR", "/NeedAppearances", "/Q", "/XFA")
            }
    return out


def _fill(path: Path) -> dict[str, str]:
    """Fill every text field and tick every box with pypdf; read the values back."""
    from pypdf import PdfReader, PdfWriter

    reader = PdfReader(str(path))
    writer = PdfWriter(clone_from=reader)
    fields = reader.get_fields() or {}
    values: dict[str, str] = {}
    for name, f in fields.items():
        ft = f.get("/FT")
        if ft == "/Tx":
            values[name] = "Test 123"
        elif ft == "/Btn" and f.get("/_States_") and not int(f.get("/Ff", 0)) & (1 << 16):
            # (push buttons hold no value; pypdf lists their stream keys as "states")
            on = [s for s in f["/_States_"] if s != "/Off"]
            if on:
                values[name] = on[0]
    for page in writer.pages:
        try:
            writer.update_page_form_field_values(page, values, auto_regenerate=False)
        except Exception:  # noqa: BLE001 - a field pypdf can't fill is compared as such
            continue
    buf = io.BytesIO()
    writer.write(buf)
    buf.seek(0)
    back = PdfReader(buf).get_fields() or {}
    return {k: str(v.get("/V", "")) for k, v in sorted(back.items())}


def _pixels(a: Path, b: Path) -> list[int]:
    import pypdfium2 as pdfium

    changed = []
    da, db = pdfium.PdfDocument(str(a)), pdfium.PdfDocument(str(b))
    for i in range(min(len(da), len(db), 40)):
        ia = da[i].render(scale=1.0, may_draw_forms=True).to_pil()
        ib = db[i].render(scale=1.0, may_draw_forms=True).to_pil()
        if ia.tobytes() != ib.tobytes():
            changed.append(i + 1)
    return changed


def run_one(args: tuple[str, str, dict[str, Any], str]) -> dict[str, Any]:
    set_name, path_s, entry, verapdf = args
    import os

    os.environ["A11Y_VERAPDF_CMD"] = verapdf
    from a11y_engine.config import Settings
    from a11y_engine.forms import FormPlan
    from a11y_engine.forms.fields import read_fields
    from a11y_engine.pdf.integrity import compare
    from a11y_engine.pipeline import JobContext, run_pipeline
    from a11y_engine.verapdf import run_verapdf

    path = Path(path_s)
    rec: dict[str, Any] = {"set": set_name, "file": entry["file"]}
    work = Path(tempfile.mkdtemp(prefix="forms-eval-"))
    t0 = time.perf_counter()
    try:
        src = work / "input.pdf"
        shutil.copyfile(path, src)
        # font embedding off: it redraws letters with a same-width font (measured on its own in
        # font_eval.py), and here every pixel that changes must come from the forms step
        settings = Settings(
            data_dir=work, claude_enabled=False, embed_fonts=False, verapdf_cmd=verapdf
        )
        ctx = JobContext("eval", entry["file"], src, work, settings)
        results = run_pipeline(ctx)
        rec["stages"] = {r.stage: r.status.value for r in results}
        rec["validate"] = next((r.summary for r in results if r.stage == "validate"), "")
        out = ctx.facts.get("output_path")
        before = ctx.facts.get("baseline")
        after = ctx.facts.get("after")
        rec["seconds"] = round(time.perf_counter() - t0, 1)
        if before is not None:
            rec["form_rules_before"] = sorted(set(FORM_RULES) & before.failed_ids)
        if out is None or after is None:
            rec["error"] = "no output"
            return rec
        rec["form_rules_after"] = sorted(set(FORM_RULES) & after.failed_ids)
        val = next((r for r in results if r.stage == "validate"), None)
        rec["rules_newly_failing"] = (val.data.get("rules_newly_failing") if val else None) or []
        integ = compare(path, out, allow_text_change=True)
        rec["drawing_changed"] = not integ.get("ok", False)
        rec["pixels_changed_pages"] = _pixels(path, out)
        snap_a, snap_b = _snapshot(path), _snapshot(out)
        rec["fields_changed"] = sorted(k for k in snap_a if snap_a.get(k) != snap_b.get(k))
        try:
            rec["fill_same"] = _fill(path) == _fill(out)
        except Exception as exc:  # noqa: BLE001
            rec["fill_same"] = f"fill failed on both? {type(exc).__name__}"
        plan = ctx.facts.get("form_plan")
        if isinstance(plan, FormPlan):
            import pikepdf

            with pikepdf.open(path) as pdf:
                keys = _keys(read_fields(pdf))
            rec["fields"] = [
                {
                    "key": k,
                    "kind": f.kind,
                    "label": f.label,
                    "source": f.source,
                    "review": f.needs_review,
                    "flags": f.flags,
                }
                for k, f in zip(keys, plan.fields, strict=True)
            ]
            rec["open_items"] = len(plan.open_items())
    except Exception as exc:  # noqa: BLE001
        rec["error"] = f"{type(exc).__name__}: {exc}"[:200]
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return rec


def score(records: list[dict[str, Any]], key: dict[str, Any]) -> dict[str, Any]:
    tally: Counter[str] = Counter()
    wrong_sure: list[str] = []
    for rec in records:
        k = key["files"].get(f"{rec['set']}/{rec['file']}")
        if not k:
            continue
        by_key = {f["key"]: f for f in rec.get("fields", [])}
        for name, accepted in k.items():
            f = by_key.get(name)
            if f is None:
                tally["missing"] += 1
                continue
            if f["source"] == "author":
                tally["author kept"] += 1
                continue
            tally["checked"] += 1
            if accepted is None:
                # no visible label: the right answer is to ask the reviewer
                tally["no label: sent to review" if f["review"] else "no label: named anyway"] += 1
                if not f["review"]:
                    wrong_sure.append(f"{rec['set']}/{rec['file']} {name}: {f['label']!r}")
                continue
            ok = matches(f["label"], accepted)
            if ok and not f["review"]:
                tally["right, sure"] += 1
            elif ok:
                tally["right, sent to review"] += 1
            elif f["review"]:
                tally["wrong, sent to review"] += 1
            else:
                tally["wrong, sure"] += 1
                wrong_sure.append(f"{rec['set']}/{rec['file']} {name}: {f['label']!r}")
    return {"tally": dict(tally), "wrong_and_sure": wrong_sure}


def main() -> None:
    import forms_set

    ap = argparse.ArgumentParser()
    ap.add_argument("--verapdf", required=True)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--out", default=str(ROOT / "eval" / "results" / "forms.json"))
    ap.add_argument("--only", nargs="*", default=None, help="file names to run")
    args = ap.parse_args()
    verapdf = str(Path(args.verapdf).resolve())
    jobs = [
        (s, str(p), e, verapdf)
        for s, p, e in forms_set.files()
        if args.only is None or e["file"] in args.only
    ]
    t0 = time.perf_counter()
    with ProcessPoolExecutor(args.workers) as ex:
        records = list(ex.map(run_one, jobs))
    key = json.loads((ROOT / "eval" / "forms" / "key.json").read_text())
    names = score(records, key)
    ok = [r for r in records if "error" not in r]
    summary = {
        "files": len(records),
        "errors": [f"{r['set']}/{r['file']}: {r['error']}" for r in records if "error" in r],
        "form_rules_clean_before": sum(1 for r in ok if not r.get("form_rules_before")),
        "form_rules_clean_after": sum(1 for r in ok if not r.get("form_rules_after")),
        "form_rule_failures_after": dict(
            Counter(x for r in ok for x in r.get("form_rules_after", []))
        ),
        "files_with_rules_newly_failing": [
            f"{r['set']}/{r['file']}: {r['rules_newly_failing']}"
            for r in ok
            if r.get("rules_newly_failing")
        ],
        "pages_changed": sum(
            len(r["pixels_changed_pages"]) + (1 if r["drawing_changed"] else 0) for r in ok
        ),
        "files_with_field_changes": [
            f"{r['set']}/{r['file']}: {r['fields_changed'][:5]}" for r in ok if r["fields_changed"]
        ],
        "fill_differs": [f"{r['set']}/{r['file']}" for r in ok if r.get("fill_same") is not True],
        "names": names,
    }
    result = {
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "seconds": round(time.perf_counter() - t0, 1),
        "summary": summary,
        "files": records,
    }
    Path(args.out).write_text(json.dumps(result, indent=1, ensure_ascii=False))
    print(json.dumps(summary, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
