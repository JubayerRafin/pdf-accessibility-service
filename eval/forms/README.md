# Form test set

46 public fillable forms used to measure the forms step ([ADR 15](../../docs/decisions/0015-forms.md)).
`manifest.json` lists each file with its source, pinned commit, SHA-256 and license; the files themselves are not
committed. `eval/scripts/forms_set.py fetch` downloads them into `eval/datasets/forms/` (about 16 MB) and checks
every hash.

| Set | Files | Source | License |
|---|---:|---|---|
| `va` | 24 | US Department of Veterans Affairs and OPM forms, from a public GitHub copy (github.com/bastosmichael/dsva-firewall-tester, `pdf/`); 6 also carry an XFA form | US federal works, public domain |
| `pdfjs` | 11 | Mozilla pdf.js test files (github.com/mozilla/pdf.js, `test/pdfs/`) | measurement only, not committed |
| `pdflib` | 4 | pdf-lib test assets (github.com/Hopding/pdf-lib, `assets/pdfs/`) | MIT |
| `corpus` | 2 | forms already in this project's corpus (LibreOffice exports) | see `docs/corpus.md` |
| `detagged` | 5 | five of the `va` forms with their tags and field names stripped, so the engine has to find every label on the page | public domain |

The government sites that publish forms (irs.gov, gsa.gov, ssa.gov, uscis.gov) could not be reached from the
build machine, so the federal forms come from the GitHub copy above.

**Answer key.** `key.json` holds the name a sighted person would give 265 fields on 15 forms, read from page
renders by hand: field id (the field's name, `#2` for repeats) to the label, `null` where the page shows no label.
Radio groups are named by their question. A name counts as right when it matches after removing "(n of m)" and
"(required)", ignoring case and punctuation, or shares at least 85% of its words (token F1).

**What `eval/scripts/forms_eval.py` measures** for every file, by running the whole pipeline with no Claude and
with font embedding off (it redraws letters with a same-width font and is measured on its own in
`font_eval.py`), so any change on a page would come from the forms step:
- veraPDF PDF/UA-1 form rules (7.18.x) before and after, and any rule newly failing;
- pages whose drawing or PDFium render changed;
- fields whose dictionary or widgets changed, other than `/TU` and the tree links (`/StructParent`, `/P`);
- the result of filling every text field and ticking every box with pypdf, before and after;
- names against the key: right and sure, right and sent to review, wrong and sent to review, wrong and sure
  (a field with no visible label that gets a name without review counts as wrong and sure). The target for
  wrong and sure is 0; on 2026-12-21 it is 0 (169 right and sure, 52 right and 33 wrong sent to review, 11
  without a label, all sent to review).

For quick work on the naming rules, the names alone can be scored in a few seconds by calling
`a11y_engine.forms.apply_forms` on each file and `forms_eval.score` on the records (no veraPDF, no pipeline);
on these forms it gives the same tally as the full run.
