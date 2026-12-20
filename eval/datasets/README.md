# Evaluation datasets

Datasets are downloaded, never committed.

- `pdf-accessibility-benchmark/`: the CC0 PDF-Accessibility-Benchmark (Kumar, Padath and Wang, ASSETS 2025),
  pinned to commit 9f176e08. Run `eval/scripts/fetch_benchmark.sh`.
- `real-world/`: public PDFs you add by hand (for example council minutes or school notices). Only add files
  that are published on a public website, and note the source URL in `real-world/README.md`.
- The six prototype samples in `reference/pdf-a11y-prototype/samples/` are always included.

Files are de-duplicated by SHA-256. One in five files (by hash) belongs to the frozen test split, which is
never used to tune the checker or the engine.
