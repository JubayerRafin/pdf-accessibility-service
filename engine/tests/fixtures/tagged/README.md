# Files that already carry tag marks

Two one-page InDesign files from the CC0 [PDF-Accessibility-Benchmark](https://github.com/Anukriti12/PDF-Accessibility-Benchmark)
(Kumar, Padath and Wang, ASSETS 2025) at commit 9f176e08, kept unchanged:

| File here | Benchmark path |
|---|---|
| marks-no-tree-empty-acroform-1.pdf | data/inputs/semantic_tagging/not_present/W2067815167.pdf |
| marks-no-tree-empty-acroform-2.pdf | data/inputs/semantic_tagging/not_present/W2895738059.pdf |

Both have marked content with MCIDs but no structure tree, and an empty AcroForm (no fields). The engine used to
take the empty AcroForm for form fields, keep the file on the repair route, and fail there because there was no
tree, so the files only got settings fixes. License: CC0 1.0.
