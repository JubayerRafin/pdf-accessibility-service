"""Measure "same picture, same description": how often two copies of a picture are found, and
how often two different pictures are wrongly called the same.

Truth comes from the files themselves: every embedded image placed on a page, keyed by its
stream bytes. Two placements of the same stream are the same picture; anything else is a
different one, unless the decoded pixels are the same (a re-encoded copy), which is counted
as the same picture and reported apart. Pairs called the same that are neither are written
to the output folder as side-by-side crops, so a person can look at every one.

    uv run --project engine python eval/scripts/same_picture_eval.py \
        --out eval/results/same-picture DIR_OR_PDF ...
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import random
import sys
import time
from pathlib import Path
from typing import Any

import pypdfium2 as pdfium
import pypdfium2.raw as raw

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "engine" / "src"))

from a11y_engine.pictures import (  # noqa: E402
    MIN_SIDE_PT,
    Fingerprint,
    fingerprint_regions,
    same_picture,
)


def placements(path: Path, max_pages: int) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    try:
        doc = pdfium.PdfDocument(str(path))
    except Exception:  # noqa: BLE001
        return out
    try:
        for pi in range(min(len(doc), max_pages)):
            page = doc[pi]
            try:
                if page.get_rotation() % 360:
                    continue
                cx0, cy0, cx1, cy1 = page.get_cropbox()
                height = cy1 - cy0
                for obj in page.get_objects(filter=(raw.FPDF_PAGEOBJ_IMAGE,), max_depth=1):
                    try:
                        x0, y0, x1, y1 = obj.get_bounds()
                        data = obj.get_data(decode_simple=False)
                        small = obj.get_bitmap(render=False).to_pil().convert("RGB").resize((24, 24))
                    except Exception:  # noqa: BLE001
                        continue
                    bbox = (x0 - cx0, y0 - cy0, x1 - cx0, y1 - cy0)
                    if min(bbox[2] - bbox[0], bbox[3] - bbox[1]) < MIN_SIDE_PT:
                        continue
                    out.append(
                        {
                            "file": str(path),
                            "page": pi,
                            "bbox": bbox,
                            "height": height,
                            "stream": hashlib.sha256(data).hexdigest()[:16],
                            "pixels": small.tobytes(),
                        }
                    )
            finally:
                page.close()
    finally:
        doc.close()
    return out


def same_pixels(a: bytes, b: bytes) -> bool:
    return sum(abs(x - y) for x, y in zip(a, b, strict=True)) / len(a) < 4.0


def save_pair(out: Path, name: str, a: dict[str, Any], b: dict[str, Any]) -> None:
    from PIL import Image

    from a11y_engine.structure.verify import crop_png

    imgs = []
    for p in (a, b):
        import io

        png = crop_png(Path(p["file"]), p["page"], p["bbox"], p["height"], scale=1.0, pad=0)
        imgs.append(Image.open(io.BytesIO(png)).convert("RGB"))
    h = max(i.height for i in imgs)
    sheet = Image.new("RGB", (sum(i.width for i in imgs) + 10, h), "white")
    sheet.paste(imgs[0], (0, 0))
    sheet.paste(imgs[1], (imgs[0].width + 10, 0))
    sheet.save(out / f"{name}.png")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("inputs", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--max-pages", type=int, default=60)
    ap.add_argument("--bits", type=int, default=6, help="hash bits allowed to differ")
    ap.add_argument("--samples", type=int, default=30, help="pairs saved as pictures, each kind")
    args = ap.parse_args()
    files = sorted(
        {f for i in args.inputs for f in ([i] if i.is_file() else i.rglob("*.pdf"))}
    )
    args.out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    items: list[dict[str, Any]] = []
    for f in files:
        ps = placements(f, args.max_pages)
        if not ps:
            continue
        prints = fingerprint_regions(f, [(p["page"], p["bbox"], p["height"]) for p in ps])
        for p, fp in zip(ps, prints, strict=True):
            p["fp"] = Fingerprint.decode(fp) if fp else None
        items.extend(ps)
    seconds = time.time() - t0
    with_fp = [p for p in items if p["fp"]]

    import a11y_engine.pictures as pictures

    sweep = {}
    pairs = list(itertools.combinations(with_fp, 2))
    for bits in (4, 6, 8, 10, 12):
        pictures.MAX_HASH_BITS = bits
        c = r = re_ = f = 0
        for a, b in pairs:
            m = pictures.same_picture(a["fp"], b["fp"])
            truth = a["stream"] == b["stream"]
            f += m and truth
            if m:
                c += 1
                r += truth
                re_ += (not truth) and same_pixels(a["pixels"], b["pixels"])
        sweep[bits] = {"called": c, "same_stream": r, "reencoded": re_, "found": f}
    pictures.MAX_HASH_BITS = args.bits

    same_pairs = found = called = right = reencoded = wrong = 0
    cross_file_same = cross_file_found = 0
    wrong_examples: dict[tuple[str, str], tuple[dict[str, Any], dict[str, Any]]] = {}
    missed_examples: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
    for a, b in itertools.combinations(with_fp, 2):
        truth = a["stream"] == b["stream"]
        match = pictures.same_picture(a["fp"], b["fp"])
        if truth:
            same_pairs += 1
            found += match
            if not match:
                missed_examples.setdefault(a["stream"], (a, b))
            if a["file"] != b["file"]:
                cross_file_same += 1
                cross_file_found += match
        if match:
            called += 1
            if truth:
                right += 1
            elif same_pixels(a["pixels"], b["pixels"]):
                reencoded += 1
            else:
                wrong += 1
                key = (min(a["stream"], b["stream"]), max(a["stream"], b["stream"]))
                wrong_examples.setdefault(key, (a, b))
    rng = random.Random(7)
    for name, pool in (("wrong", list(wrong_examples.values())), ("missed", list(missed_examples.values()))):
        for n, (a, b) in enumerate(rng.sample(pool, min(len(pool), args.samples))):
            save_pair(args.out, f"{name}-{n:03d}", a, b)

    result = {
        "files": len(files),
        "files_with_pictures": len({p["file"] for p in items}),
        "pictures": len(items),
        "pictures_with_fingerprint": len(with_fp),
        "fingerprint_seconds": round(seconds, 1),
        "pairs_same_stream": same_pairs,
        "pairs_same_stream_found": found,
        "recall": round(found / same_pairs, 4) if same_pairs else None,
        "cross_file_pairs_same_stream": cross_file_same,
        "cross_file_found": cross_file_found,
        "pairs_called_same": called,
        "called_same_and_same_stream": right,
        "called_same_reencoded_copy": reencoded,
        "called_same_but_different": wrong,
        "distinct_picture_pairs_called_same_but_different": len(wrong_examples),
        "distinct_pictures_missed": len(missed_examples),
        "precision_lower_bound": round((right + reencoded) / called, 4) if called else None,
        "hash_bits": args.bits,
        "sweep": sweep,
    }
    (args.out / "result.json").write_text(json.dumps(result, indent=1))
    print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
