# Real public PDFs, before and after

Four real documents published by the U.S. Congress and its Congressional Data Task Force, run through the
checker and veraPDF before and after the fix engine. They are works of the U.S. Government and public domain,
so the originals and the fixed copies can be kept here.

> **Status (2026-12-20):** the "after" files below come from **phase 1** of the engine, which only fixes
> document settings. Tagging, reading order and picture descriptions come with the structure fixes in phase 2;
> this page will be measured again then. None of these files passes every PDF/UA rule yet, and no automated
> tool can say a file is accessible to every reader.

| File | What it is | Checker score before → after | veraPDF rules failed before → after | Pages look the same |
|---|---|---:|---:|---|
| [Agenda-03-19-2024.pdf](before/Agenda-03-19-2024.pdf) → [fixed](after/Agenda-03-19-2024.pdf) | Meeting agenda, 1 page, untagged | 41 → 49 | 6 → 4 | yes, 0 pixels changed |
| [CDTF-agenda-December-3-2026.pdf](before/CDTF-agenda-December-3-2026.pdf) → [fixed](after/CDTF-agenda-December-3-2026.pdf) | Meeting agenda, 1 page, untagged | 43 → 49 | 9 → 6 | yes, 0 pixels changed |
| [Clerk-Initial-Unique-ID.pdf](before/Clerk-Initial-Unique-ID.pdf) → [fixed](after/Clerk-Initial-Unique-ID.pdf) | Cover letter and report, 5 pages, tagged | 66 → 85 | 11 → 5 | yes, 0 pixels changed |
| [Excerpt-DataGovernance.pdf](before/Excerpt-DataGovernance.pdf) → [fixed](after/Excerpt-DataGovernance.pdf) | Report excerpt, 2 pages, tagged | 86 → 97 | 9 → 6 | yes, 0 pixels changed |

Measured with veraPDF 1.30.4 (PDF/UA-1 profile) and the site's own checker. Every page of both versions was
rendered at 72 dpi and compared pixel by pixel, and the engine also checked that the extracted text is
identical. All numbers are in [results.json](results.json).

## What the engine changed

| File | Title | Language | Other |
|---|---|---|---|
| Agenda, March 2024 | "Microsoft Word - CDTF-march 2024 -meeting agenda.docx" → "Congressional Data Task Force" | none → en | viewer shows the title, not the file name |
| Agenda, December 2026 | "Microsoft Word - CDTF-agenda-December-3-2026.docx" → "CONGRESSIONAL DATA TASK FORCE" | none → en | viewer shows the title |
| Clerk report | none → "The Honorable Zoe Lofgren" | none → en | viewer shows the title |
| Data governance excerpt | kept | none → en | tab order follows the structure |

Titles that the engine made up are flagged for the reviewer, and two of the three need one:

- The Clerk report's title was taken from the first line of text, which is the addressee of the cover letter.
  A person should change it to "Report: Assignment of Unique Identifiers for Reports Filed by Registered
  Lobbyists".
- The December agenda's title is in capitals; "Congressional Data Task Force agenda, December 3, 2026" reads
  better in a screen reader's list of open files.

One rule shows up as a new failure after the fix: 5-1, the PDF/UA identifier. veraPDF only checks it once a file
has an XMP metadata stream, and the engine never adds that identifier on its own, because it would claim a
standard the file doesn't meet yet.

## What still fails, and who fixes it

| Problem | Files | veraPDF rules | Who fixes it |
|---|---|---|---|
| No tags at all, so a screen reader gets no headings, lists or reading order | both agendas | 6.2-1, 7.1-11, 7.1-3 | engine phase 2 (tagging and reading order), then a person checks the order |
| The letterhead and signature pictures have no description and aren't marked as decoration | Clerk report | 7.3-1 | engine phase 2 drafts a description or marks decoration, a person approves it |
| Links with no description (2 of 2 and 6 of 6) | Clerk report, data governance excerpt | 7.18.1-2, 7.18.5-2 | engine phase 2 writes them from the link text, a person checks the wording |
| The first heading is level 3, and footnotes have no ID | data governance excerpt | 7.4.2-1, 7.9-1 | engine phase 2 |
| Some letters come out wrong when copied or read aloud ("Legisla ve" for "Legislative", from the "ti" ligature). The checker doesn't catch this one yet; veraPDF does | December agenda | 7.21.7-1 | needs a character map fix in the font; a person should listen to the result |
| 4 of 9 fonts not embedded (Times New Roman, Times New Roman Bold, Arial) | Clerk report | 7.21.4.1-1 | not planned yet: needs the fonts or a font repair step |
| An embedded font's list of characters is incomplete | December agenda, excerpt | 7.21.4.2-2 | not planned yet: a font repair step can rebuild the list |

Even with every rule passing, a person still has to check that the reading order makes sense, that picture
descriptions say what matters, and that colour and layout don't carry meaning on their own.

## Sources

All four files come from the Government Publishing Office's public repository
[usgpo/innovation](https://github.com/usgpo/innovation) at commit `f62ac265`, downloaded on 2026-12-20. Their
public addresses are in [sources.json](sources.json). The repository states that its content is a work of the
U.S. Government (17 U.S.C. 105) and also dedicates it to the public domain under CC0 1.0. The files are kept
here unchanged in [before/](before/); [after/](after/) holds the engine's output.

## Run it again

```bash
make install && make verapdf
engine/.venv/bin/python eval/scripts/showcase.py --verapdf eval/.cache/verapdf/verapdf
```

This needs `pdftoppm` (poppler-utils). It rewrites `after/` and `results.json` and prints the summary table.
