# Evaluation datasets

Datasets are downloaded, never committed.

- `pdf-accessibility-benchmark/`: the CC0 PDF-Accessibility-Benchmark (Kumar, Padath and Wang, ASSETS 2025),
  pinned to commit 9f176e08. Run `eval/scripts/fetch_benchmark.sh`.
- `headings/`: six City of Dublin agendas, staff reports and notices that Acrobat or Word tagged with no
  headings, from an archive of the city's pages at a pinned commit. Run
  `engine/.venv/bin/python eval/scripts/heading_eval.py fetch`; the hand key is `eval/headings/key.json`.
- `real-world/`: public PDFs you add by hand (for example council minutes or school notices). Only add files
  that are published on a public website, and note the source URL in `real-world/README.md`.
- The six prototype samples in `reference/pdf-a11y-prototype/samples/` are always included.
- `synthetic/`: 24 Word-style documents (agendas, minutes, policies, reports, notices, newsletters) that we
  generate with `eval/scripts/make_synthetic.py` and LibreOffice, exported without tags. Their headings, levels
  and reading order are known from the source (`labels.json`). They are our own work, so they are committed
  (about 0.8 MB) and CI does not need LibreOffice.

Files are de-duplicated by SHA-256. One in five files (by hash) belongs to the frozen test split, which is
never used to tune the checker or the engine.
