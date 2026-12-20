# Real public PDFs, before and after

Four real documents published by the U.S. Congress and its Congressional Data Task Force, run through the
checker and veraPDF before and after the fix engine. They are works of the U.S. Government and public domain,
so the originals and the fixed copies can be kept here.

| File | What it is | Checker score before → after | veraPDF rules failed before → after | Pages look the same |
|---|---|---:|---:|---|
| [Agenda-03-19-2024.pdf](before/Agenda-03-19-2024.pdf) → [fixed](after/Agenda-03-19-2024.pdf) | Meeting agenda, 1 page, untagged | 41 → 97 | 6 → 0 | yes, 0 pixels changed |
| [CDTF-agenda-December-3-2026.pdf](before/CDTF-agenda-December-3-2026.pdf) → [fixed](after/CDTF-agenda-December-3-2026.pdf) | Meeting agenda, 1 page, untagged | 43 → 100 | 9 → 2 | yes, 0 pixels changed |
| [Clerk-Initial-Unique-ID.pdf](before/Clerk-Initial-Unique-ID.pdf) → [fixed](after/Clerk-Initial-Unique-ID.pdf) | Cover letter and report, 5 pages, already tagged | 66 → 87 | 11 → 2 | yes, 0 pixels changed |
| [Excerpt-DataGovernance.pdf](before/Excerpt-DataGovernance.pdf) → [fixed](after/Excerpt-DataGovernance.pdf) | Report excerpt, 2 pages, already tagged | 86 → 100 | 9 → 0 | yes, 0 pixels changed |

Measured 2026-12-20 with veraPDF 1.30.4 (PDF/UA-1 profile) and the site's own checker, with the engine that
repairs existing tags ([ADR 10](../decisions/0010-repair-existing-tags.md)) and no Claude API key. Every page of both versions was rendered at 72 dpi and compared pixel by
pixel, and the engine also checked that the extracted text is identical. All numbers are in
[results.json](results.json); the structure the engine found for each untagged file is in its `.plan.json` file,
and what it repaired in each tagged file in its `.repair.json` file, in [after/](after/).

A good score is not the same as an accessible file. These are the engine's results **before** the review by a
person that every file gets, and the sections below list what that person still has to check.

## What the engine did, and what a person still checks

**March 2024 agenda** (untagged): the engine tagged 5 paragraphs and a list of 16 agenda items, set the title and
language, and made the viewer show the title. veraPDF finds no failing machine-checkable rule, so the engine also
added the PDF/UA identifier. A person still has to:

- make "Congressional Data Task Force" and "Agenda" headings; they are tagged as plain paragraphs,
- nest items a to e under items 4 and 5; all 16 items are in one flat list,
- confirm the title "Congressional Data Task Force", which the engine took from the first line.

**December 2026 agenda** (untagged): the engine tagged 2 level-1 headings, a level-2 "Agenda" heading, 3 lists
with 16 items and 3 paragraphs, and set the title and language. A person still has to:

- fix the words that come out wrong when copied or read aloud, such as "Legisla ve" for "Legislative" and
  "Organiza ons" for "Organizations". The font draws "ti" as one joined letter with no text behind it. veraPDF
  flags this (rule 7.21.7-1); the checker doesn't catch it yet. Until it is fixed, the engine doesn't add the
  PDF/UA identifier, so rule 5-1 also still fails.
- make "Legislative Branch Organizations" and "Cross-Organizational Working Groups and Initiatives" headings (each
  is tagged as part of the paragraph below it), and make the date line plain text rather than a second level-1
  heading,
- change the title "CONGRESSIONAL DATA TASK FORCE" to something like "Congressional Data Task Force agenda,
  December 3, 2026".

**Clerk report** (already tagged): the engine kept the author's tags (7 level-1 and 9 level-2 headings, 9 lists
with 37 items, 2 links, 1 figure) and repaired them: both links got a description, and the figure on page 1,
which had none, got the placeholder. Settings: language, title, the title shown in the viewer, and text maps for
6 fonts. A person still has to:

- describe the picture on page 1, or mark it as decoration; approval waits for this,
- change the title. The engine took the first line, which is the name of the person the letter is addressed to;
  it should be "Report: Assignment of Unique Identifiers for Reports Filed by Registered Lobbyists",
- deal with 4 of the report's 9 fonts, which aren't embedded (rule 7.21.4.1-1). The engine never embeds a font
  itself, because a substitute font could change how the page looks. Until then the PDF/UA identifier isn't
  added either (rule 5-1).

**Data governance excerpt** (already tagged): the engine kept the author's tags and repaired them: the 6 links got
descriptions, the 3 footnotes got IDs, 3 role-map entries that renamed standard tags were removed, and the
headings, which started at level 3 because the file is an excerpt, now start at level 1 with no skipped level.
veraPDF finds no failing machine-checkable rule, so the PDF/UA identifier was added. A person still has to:

- check the two heading levels the engine changed (the first heading is now H1, and an empty heading is H2),
- check the title and that the reading order still makes sense.

The engine wrote no picture descriptions for these four files. With no Claude API key, any picture without a
description gets the placeholder "Description needed", which the review console won't let a person approve.
Descriptions the author wrote are always kept.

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

This needs `pdftoppm` (poppler-utils). It rewrites `after/` and `results.json` and prints the summary table. To
fix one file of your own, use `make fix PDF=path/to/file.pdf`.
