# 7. Evaluation on a public benchmark with a frozen test split

Date: 2026-12-20 · Status: accepted

**Decision.** Use the CC0 PDF-Accessibility-Benchmark (Kumar, Padath and Wang, ASSETS 2025) pinned to commit
9f176e08, plus the prototype samples and any public PDFs added to `eval/datasets/real-world/`. Files are
de-duplicated by SHA-256; one in five (by hash) is a frozen test split never used to tune rules. Agreement is
measured only on rules both tools test; checks that veraPDF runs only on tags are compared on tagged files.
**Consequences.** Checker changes were made by reading dev-split disagreements only; the README reports both
the overall and the test-split number.
