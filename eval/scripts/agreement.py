"""Agreement between the browser checker and veraPDF on the rules both test.

Reads eval/results/baseline.json (veraPDF) and eval/results/checker.json, writes
eval/results/agreement.json and prints a Markdown table for the README.

A checker result "flags a problem" when it is fail or warn. veraPDF flags a problem when any
of the mapped rules fails. Files where the checker says na/unknown, or that veraPDF could
not validate, are left out of that check's comparison. Some checks only compare on tagged
files, because veraPDF only runs those rules on tags (for example, it does not ask for
alt text in an untagged file, while the checker does).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# checker check -> (veraPDF rules, compare only on tagged files)
MAPPING: dict[str, tuple[list[str], bool]] = {
    "tagged": (["6.2-1", "7.1-11"], False),
    "displayTitle": (["7.1-10"], False),
    "metadata": (["7.1-8", "7.1-9"], False),
    "lang": (["7.2-34"], False),
    "contentTagged": (["7.1-3"], False),
    "roles": (["7.1-5"], True),
    "alt": (["7.3-1"], True),
    "headingOrder": (["7.4.2-1"], True),
    "lists": (["7.2-20"], True),
    "tableScope": (["7.5-1"], True),
    "tabOrder": (["7.18.3-1"], False),
    "formFields": (["7.18.1-3"], False),
    "formTags": (["7.18.4-1"], True),
    "linkTags": (["7.18.5-1"], False),
    "linkText": (["7.18.5-2"], False),
    "fonts": (["7.21.4.1-1"], False),
    "unicode": (["7.21.7-1"], False),
    "permissions": (["7.16-1"], False),
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--small", action="store_true")
    ap.add_argument(
        "--reader", choices=["auto", "pdf.js"], default="auto", help="pdf.js: score the backup reader alone"
    )
    args = ap.parse_args()
    sfx = "-small" if args.small else ""
    rsfx = "-pdfjs" if args.reader == "pdf.js" else ""
    base = json.loads((ROOT / f"eval/results/baseline{sfx}.json").read_text())
    chk = {f["id"]: f for f in json.loads((ROOT / f"eval/results/checker{rsfx}{sfx}.json").read_text())["files"]}

    rows = []
    totals = {"all": [0, 0], "test": [0, 0]}
    for check, (rules, tagged_only) in MAPPING.items():
        n = agree = tp = fp = fn = 0
        n_test = agree_test = 0
        for f in base["files"]:
            v = f["verapdf"]
            c = chk.get(f["id"])
            if "error" in v or c is None or "error" in c:
                continue
            ours = c["checks"].get(check)
            if ours not in ("pass", "warn", "fail"):
                continue
            if tagged_only and c["checks"].get("tagged") != "pass":
                continue
            ours_flag = ours != "pass"
            vera_flag = any(r in v["failed"] for r in rules)
            n += 1
            ok = ours_flag == vera_flag
            agree += ok
            tp += ours_flag and vera_flag
            fp += ours_flag and not vera_flag
            fn += vera_flag and not ours_flag
            if f["split"] == "test":
                n_test += 1
                agree_test += ok
        totals["all"][0] += agree
        totals["all"][1] += n
        totals["test"][0] += agree_test
        totals["test"][1] += n_test
        rows.append(
            {
                "check": check,
                "verapdf_rules": rules,
                "tagged_files_only": tagged_only,
                "files": n,
                "agreement": round(agree / n, 4) if n else None,
                "test_files": n_test,
                "test_agreement": round(agree_test / n_test, 4) if n_test else None,
                "both_flag": tp,
                "only_checker_flags": fp,
                "only_verapdf_flags": fn,
            }
        )
    summary = {
        "pairs": totals["all"][1],
        "agreement": round(totals["all"][0] / totals["all"][1], 4),
        "test_pairs": totals["test"][1],
        "test_agreement": round(totals["test"][0] / totals["test"][1], 4) if totals["test"][1] else None,
        "target": 0.90,
    }
    out = {"generated_at": base["generated_at"], "dataset": base["dataset"], "summary": summary, "checks": rows}
    (ROOT / f"eval/results/agreement{rsfx}{sfx}.json").write_text(json.dumps(out, indent=1))

    print(f"Overall agreement {summary['agreement']:.1%} on {summary['pairs']} file-rule pairs "
          f"(frozen test split {summary['test_agreement'] or 0:.1%} on {summary['test_pairs']}).\n")
    print("| Check | veraPDF rules | Files | Agreement | Only checker flags | Only veraPDF flags |")
    print("|---|---|---:|---:|---:|---:|")
    for r in rows:
        if not r["files"]:
            continue
        print(f"| {r['check']}{' (tagged files)' if r['tagged_files_only'] else ''} | "
              f"{', '.join(r['verapdf_rules'])} | {r['files']} | {r['agreement']:.1%} | "
              f"{r['only_checker_flags']} | {r['only_verapdf_flags']} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
