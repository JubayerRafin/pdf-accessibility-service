# Regression fixtures for the checker

| File | What it covers | Source and license |
|---|---|---|
| `2019-LDTC-Report.pdf` | Encrypted (RC4, owner password only), linearized, compressed object streams. pdf-lib could not open it, and the old checker scored it 100. | US House / GPO, [usgpo/innovation](https://github.com/usgpo/innovation) at f62ac265, `resources/LDTC2019/2019-LDTC-Report.pdf`. Public domain (17 U.S.C. 105) and CC0 1.0. |
| `libreoffice-writer-tagged-ko--owner-aes256-objstm.pdf` | Korean tagged file, AES-256 owner password, object streams: read by the pdf.js backup. | Made by `eval/scripts/corpus.py generate` from `eval/corpus/seeds/`. MIT. |
| `libreoffice-writer-tagged-en--owner-rc4-40.pdf` | Encrypted file pdf-lib can open; strings come from pdf.js. | Same. MIT. |
| `libreoffice-writer-tagged-en--truncated.pdf` | Last 15% cut off: must give a clear message, not a score. | Same. MIT. |
| `libreoffice-writer-tagged-en--bad-startxref.pdf` | Broken startxref offset. | Same. MIT. |
| `reportlab-form-en--owner-aes256-objstm.pdf` | Encrypted form with links and fields: tab order can't be read, so the score is a floor. | Same. MIT. |
| `verapdf-7.16-t01-fail-a.pdf`, `verapdf-7.16-t01-pass-a.pdf` | Encryption that blocks screen readers, and one that allows them. pdf-lib can't open the first. | [veraPDF-corpus](https://github.com/veraPDF/veraPDF-corpus) at bb75f4f0, `PDF_UA-1/7.16 Security/`. CC BY 4.0, veraPDF Consortium. |
| `engine-agenda-text-in-figure.pdf` | The repair engine's output from before the fix: shaded rows behind the agenda were taken for a chart, so almost all the text was tagged as one picture with "Description needed". Must not score 100. | Made by `make fix` from the Congressional Data Task Force agenda for December 3, 2026 ([usgpo/innovation](https://github.com/usgpo/innovation), `resources/CDTF20261203/`). Public domain (17 U.S.C. 105) and CC0 1.0. |
| `engine-agenda-fixed.pdf` | The same agenda from the fixed engine: headings, 16 list items and paragraphs, no picture. | Same. |
