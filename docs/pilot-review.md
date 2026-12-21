# Pilot review: the whole service, used as a town clerk would

Done on 2026-12-20 to find what would hurt a first pilot. Gaps are ranked by how much they would cost a
pilot client: a promise not kept or a wrong file first, then quality a screen reader user would notice, then
time and comfort. The quick, safe ones are fixed (see [what was fixed](#fixed-in-this-review)); the rest are
the backlog, with a recommendation for what to build next.

## How it was run

- **Stack:** the API, one RQ worker, Redis and the website on one 4 vCPU machine, CPU only, with veraPDF
  1.30.4 and Docling's table models. The Docker images couldn't be built on this machine (its network blocks
  the uv image and the PyTorch CPU index), so the same code ran outside Docker with SQLite instead of
  Postgres. CI builds and runs the Docker stack on every pull request.
- **Client steps:** a pilot access link from `a11y-engine pilot add`, one batch of 17 files sent through the
  same API calls the upload page makes, the queue followed until every file stopped, then the reports, the
  fixed files and the batch ZIP downloaded.
- **Reviewer steps:** the review API that the console uses; each file opened, its open items read, picture
  descriptions written, then approved, except one scan that was not released.
- **Not covered:** clicking through the pages in a browser. No browser could be started on this machine, so
  the upload page and the review console were read in code and through their Playwright tests (which run in
  CI against a mocked engine), not used by hand.

### The batch

Fresh public files that no test had used: council and planning documents published by two California cities,
picked to look like what a small town's clerk holds. They are not in the repository; the list is here so the
run can be repeated.

| Kind | Files | Source |
|---|---:|---|
| Ordinances from Word, untagged (2010, 2012, 2019) | 3 | [cityofsanmateo/law-docs](https://github.com/cityofsanmateo/law-docs) (the City of San Mateo's own repository), `ordinances/2010/adopted/2010-7.pdf`, `2012/…/2012-6.pdf`, `2019/…/2019-3.pdf` |
| Ordinances from Word, tagged (2013, 2016) | 2 | same, `2013-4.pdf`, `2016-5.pdf` |
| Ordinances scanned, no text (2 and 19 pages) | 2 | same, `2020-14.pdf`, `2026-08.pdf` |
| Planning commission agendas and staff reports, tagged by Acrobat | 3 | [amazingandyyy/dublin-threads](https://github.com/amazingandyyy/dublin-threads) (an archive of City of Dublin pages), `June-23-2026-planning-commission-agenda.pdf`, `Planning-Commission-Agenda-Staff-Report-December-9-2025.pdf`, `Planning-Commission-Staff-Report-11.23.2021.pdf` |
| Planning commission resolution, 33 pages, tagged | 1 | same, `Planning-Commission-Resolution-No.-21-11.pdf` |
| Public notices from Word, tagged | 2 | same, `Notice-of-Intent-Inspiration-Drive.pdf`, `Community-Meeting-Notice-Dublin-Senior-Living.pdf` |
| Notice of determination, scanned | 1 | same, `NOD-Filed-051822.pdf` |
| Registration form with fields | 1 | [found/refin](https://github.com/found/refin), `public/documents/DaytonMuddler_Registration.pdf` |
| Web pages saved with a `.pdf` name ("minutes") | 2 | same, `public/documents/1-20-11minutes.pdf`, `02-17-2011.pdf` |

## What happened

| | Before the fixes | After |
|---|---:|---|
| Files accepted | 15 of 17; the 2 web pages refused as "not a PDF or a ZIP of PDF files" | 15 of 17; the 2 web pages refused with "a web page saved with a .pdf name" and what to do |
| Time from upload to the last file waiting for review | 142 s (one worker, 3 cores) | not measured again (the machine was busy with the evaluation) |
| Files waiting for review | 14 | 15 |
| Files that failed | 1: a 19-page scan, stopped by the engine's final check | 0 |
| Clients told "we will look at it and contact you" whom the reviewer could see | 0 of 2 (the failed scan and the file not released) | 2 of 2 |
| veraPDF rules failing, untagged Word ordinances | 8 → 0 on both | 8 → 0 on both |
| Headings on those two ordinances | 1 (a bold section title), 0 | 3 and 2, each to be confirmed by the reviewer |
| Lettered and numbered items read as list items | 10 of 15; the 5 lettered items were 10 paragraphs ("a." alone, then its text) | 15 of 15 |
| "Section 1." read before its text | no | yes |
| Title a screen reader announces first, Word ordinance | "Microsoft Word - Ord 6 _6-4_ Sewer Service Rate 2012" | "ORDINANCE NO. 2012 – 6", to be confirmed |
| Client report lists the title and language fixes | never | yes |
| Machine checks that still fail, in the client report | the standard's wording ("…shall be specified using the PDF/UA Identification extension schema") | plain words, and the PDF/UA mark explained instead of listed as a failure |
| Why a scan wasn't tagged, in the client report | "The engine said: Not tagged: no readable content found A person has to add the tags." | what the file is, that it needs text recognition, and to talk to us before publishing it |

The layout change was also measured on the engine's gate set (`eval/scripts/structure_eval.py`): still 82 of
96 simple born-digital files clean in veraPDF and 0 pages that look different, heading F1 and reading order
unchanged at 1.0 on the synthetic Word-style set, and 11 benchmark files whose list items got their hanging
lines back (in one paper 28 stray paragraphs rejoined their items).

veraPDF rules failing before → after for the rest: tagged Word notices 5 → 0 and 5 → 0, tagged ordinances
7 → 0 and 8 → 2, the form 9 → 2, the agendas and staff reports 7 → 2, 8 → 2 and 10 → 5, the resolution
11 → 6, the scans 5 → 4, 5 → 4 and 6 → 5, and the scan with hidden text 8 → 6. No page looked different on
any file.

## Ranked gaps

### Fixed in this review

1. **Failed files were invisible.** The client reads "We will look at it and contact you", but the review
   console listed only files waiting for review; a failed run was only in the worker's log. The console now
   has "Clients waiting to hear from you": every failed run and every file not released, with the client's
   name and the reason, until the file is deleted (`GET /v1/review/attention`).
2. **Image-only scans failed the run.** With no text, the language can't be told; writing the title into the
   XMP metadata then broke PDF/UA rule 7.2-33, and creating an empty XMP stream exposed 7.1-9, so the final
   check stopped the run. Now, with no language, the title goes into the Info dictionary only and no XMP
   stream is created; once the reviewer sets the language, both are written.
3. **The client report left out or garbled what matters.** Title and language fixes were never listed (the
   report read the wrong key), "Marked page headers, footers and page numbers as decoration" was claimed even
   when there were none, the checks still failing were quoted from the standard, and a scan got the
   engine's internal message. All four are fixed and tested.
4. **Ordinances and resolutions from Word were tagged flat.** Their titles are centred capitals at body size,
   their labels ("a.", "1.", "Section 1.") are set apart by a tab, and list items hang under their text. The
   labels became paragraphs of their own, "Section 1." was read after its text, each item's second line was a
   separate paragraph, and one ordinance had no heading at all. Labels now stay with their text, items keep
   their hanging lines, and centred capital titles become headings that the reviewer must confirm. A
   document with no heading at all asks the reviewer about its first line.
5. **Titles written by Word itself** ("Microsoft Word - …", "Document1") were kept, so a screen reader opened
   with the author's file name. They are replaced by the first line of text, for the reviewer to check.
6. **An untagged scan could be released without a warning** in the console. The console now says that
   releasing it gives the client a file a screen reader still can't use, and that the client's report says
   so.
7. **A web page saved with a `.pdf` name** (a site's error page or the page around the document) got "not a
   PDF or a ZIP of PDF files". The message now says what it is and how to get the real PDF.
8. **The console named files by job number.** It now shows the client's file name.

### Still to build, most important first

1. **Scans (4 of 15 files, 27%).** Three had no text at all and one (made by a records system, SIRE) had a
   hidden text layer from text recognition; none was tagged. Town archives are full of both. The OCR work in
   progress (PR #22) is the biggest single gain for a pilot. It must also take scans that already have a
   hidden text layer: those are refused today as "scanned page (invisible text layer)".
2. **Author tags with no structure.** Acrobat-tagged agendas kept the author's tags: dozens of paragraphs and
   not one heading, so a screen reader user can't jump to an item. **Done** ([ADR 19](decisions/0019-headings-inside-author-tags.md)):
   the repair now turns the author's paragraphs that look like headings on the page into headings, in place,
   keeping every author tag; list items stay list items with the heading inside them, and the unsure ones go
   to the reviewer, who can keep or turn back each one. Most bold on these agendas is drawn by Word with a
   stroke on a regular font, which a font-name test never saw. On five of the batch's files (the two agendas,
   the staff report and the two notices) and one more council agenda from the same city, keyed by hand
   (`eval/scripts/heading_eval.py`): 84 of the 85 headings a reader sees are now headings (3 before), none of
   the 101 added is wrong, 98.8% are at the key's level, no page changed and no heading rule fails. The one missed ("Additional Meeting
   Procedures" on the December 2025 agenda) is text the author left out of the tags.
3. **Machine checks left on Acrobat-tagged files.** The staff reports and the resolution still fail 2 to 6
   rules: artifacts inside tagged content and the reverse (491 checks on the resolution), table rows holding
   other elements, and content outside the tags (19 checks on each agenda). The work in progress on the
   remaining veraPDF failures (PR #25) covers these; until it lands, the reviewer can only pass them on.
   **Done** (PR #25): 347 of 370 tagged files and 110 of 124 untagged files now pass every machine check.
4. **Forms.** Merged since this run (PR #21). In a hand check of 265 fields, 4 got a wrong name with no
   review, mostly where the file's text runs words together, and the SF-52 form still stops at the final
   check. In this batch's form, the reviewer had 12 pictures to describe on the first page, and its other
   two pages are scanned images.
5. **Picture descriptions take most of the review.** 23 of the batch's 26 open items were pictures with no
   description. Two changes cut review time: drafts from Claude (the code is in; the key goes in the
   server's environment, at the owner's cost) and "same picture, same description" (**done**, PR #28,
   [ADR 18](decisions/0018-same-picture.md)): a picture that appears again (a city seal, a logo, a signature)
   is described once and the reviewer picks the copies that take the same words.
6. **Nobody tells the client when files are ready.** The upload page updates while it is open, but a clerk
   who closes it has to come back and check. An email when a batch is ready or a file is held back needs a
   mail service, which is the owner's choice and cost. **Code done**: one message per finished batch through
   any SMTP server, off until the owner sets one ([runbook](runbook.md#messages-when-a-batch-is-done)).
7. **The review console has no read-aloud view.** **Done** (PR #32): the last step has "Read it as a screen
   reader will", the fixed file's own tags in reading order with heading levels, list nesting, table rows and
   picture descriptions, and counts of what a screen reader user would trip over (no headings, pictures with no
   description, empty items, characters that can't be read as letters). It reads the fixed file, so it shows
   what the client gets whichever way the tags were made.
8. **A real browser walk-through.** The pages are tested with a mocked engine; a run of the Playwright tests
   against the live Docker stack in CI would catch a page and API that drift apart. **Done**: CI now runs the
   upload page and the review console in Chromium against the whole stack behind Caddy, a client uploading
   and a reviewer opening the read-aloud view, marking items checked and releasing the file.
9. **Word's joined letters read wrong.** **Done** (PR #33): in the CDTF agenda, Calibri's "ti" ligature had no
   text map entry, so "Legislative" reached a screen reader as "LegislaƟve" on 16 of 22 lines. The engine now
   maps Calibri's ligature glyphs to their letters where the file confirms them (README, "Joined letters").
10. **No inventory of a town's PDFs.** From the competitor research ([competitors.md](competitors.md)): Code for
    America's open tool and Siteimprove start by listing every PDF on a town's site, sorted by kind and by the
    archive exception. A clerk needs that list before deciding what to send. **Done** (PR #35):
    `a11y-engine inventory` lists a town's PDFs from a sitemap, pages or links, checks each safely, and writes
    an accessible HTML report, a CSV and JSON (runbook, "Inventory of a town's PDFs"). **Since then**: the
    crawler finds them from the site's address alone, links without `.pdf` included, and turns the list into
    ZIPs or a pilot client's batches (ADR 21, runbook "Every PDF on a client's website").
11. **No one-page summary to file.** Some competitors hand back a conformance summary per file. **Already
    there**: every batch ZIP holds `summary.html`, one accessible page with each file's result, and each file
    has its own report.
12. **Word's bullets read as private-use characters.** **Done**: in the second pilot every bullet of a list
    printed with Microsoft Print to PDF reached a screen reader as U+F0B7. Symbol and Wingdings characters now get
    their real characters in the text map (README, "Bullets from Symbol and Wingdings").

### Recommendation

Build next, in this order: finish and merge OCR (PR #22), including scans with a hidden text layer, because a
quarter of a clerk's files are scans and today they come back untouched; then headings inside author tags,
because agendas are the files clerks publish most often; then "same picture, same description" in the
review console, the cheapest way to shorten review. Ask the owner about the Claude key and an email
service when the first client is close. All three have been built since: OCR (PR #22), same picture
(PR #28, ADR 18) and headings inside author tags (ADR 19).

## Run it again

```bash
# the stack outside Docker (see docs/runbook.md for the variables), then:
engine/.venv/bin/a11y-engine pilot add "Test clerk"      # prints an access link
python3 deploy/smoke_test.py --api http://127.0.0.1:8000 --access-link "<link>" \
  --reviewer-token "$A11Y_REVIEWER_TOKEN" path/to/batch/*.pdf
```

The smoke test approves every file with placeholder descriptions; for a review like this one, stop before
approval and open each file in the console.

# Second pilot review: Cheyenne and Laramie County, Wyoming

Done on 2026-12-21 with files from towns and tools the first review didn't use, after OCR, forms, same-picture,
fair turns in the queue, signed links kept out of logs, the read-aloud view and Word's joined letters had
landed. Same method and machine as the first review (the stack outside Docker, one worker, CPU only, veraPDF
1.30.4), with one pilot client sending one batch.

## The batch

18 public records of the City of Cheyenne and Laramie County, from the archive
[therealwindycity/cheyenne-archives-2025-2026](https://github.com/therealwindycity/cheyenne-archives-2025-2026):
county commission agendas and minutes and planning commission files exported by Crystal Reports (4), council
packet items from Word, tagged (8) and printed with Microsoft Print to PDF (1), a 73-page council packet with
maps and an audit report, a 34-page PowerPoint presentation with engineering drawings, a scanned committee
minutes with the scanner's own text layer (Xerox AltaLink), utility board and committee agendas from Word and
Acrobat (3), and one "agenda" that is a web page saved with a `.pdf` name.

## What it found, and what was fixed

| | Before the fixes | After |
|---|---:|---:|
| Files accepted | 17 of 18; the web page refused as "not a PDF or a ZIP of PDF files" | 17 of 18; refused as "a web page saved with a .pdf name", with what to do |
| Time to the last file waiting for review | 190 s | 193 s |
| Files with no machine check failing | 14 of 17 | 15 of 17 |
| Items for the reviewer | 1,247 | 146 |
| Pictures to describe | 1,256 | 175 |
| Blank lines a screen reader announces | 855 in 11 files | 1 |
| Lines with a character a screen reader can't read | 11 | 7 (map labels in a picture's own text layer) |
| Files the reviewer was told "arrived damaged" | 4 | 0 |

1. **Word's blank lines.** Every empty line of a tagged Word file is a tagged paragraph: 308 of 680 lines of
   one ordinance were "blank". They are now artifacts (README, "Blank lines and drawings in pieces").
2. **Drawings in pieces.** The PowerPoint presentation's CAD drawings arrived with each stroke as its own
   figure: 1,142 pictures to describe, 984 on one slide. Pieces of one picture are now joined: 62 left.
3. **A false "damaged" warning.** Crystal Reports writes link annotations with a key twice. qpdf warns, and
   the reviewer and client were told the file arrived damaged. Faults that lose nothing are now tidied
   quietly; real repairs still warn.
4. **A title veraPDF couldn't see.** The Xerox scanner writes its metadata with `about` instead of
   `rdf:about`; the title written into it was invisible to veraPDF (rule 7.1-9). The metadata is tidied before
   the title is written, and that file is now clean.
5. **The web page refused with a generic message.** It began with a tracking `<script>`, which the check for
   HTML didn't know. Any page that starts with an HTML tag is now named as a web page.
6. **One item per block when a page's reading order was unclear.** The audit letter's three-column
   letterhead made the order of page 1 uncertain, and each of its 22 blocks became its own review item. It is
   now one item for the page; checking it still confirms every block.
7. **Bullets as private-use characters.** Word's Symbol bullets, printed with Microsoft Print to PDF, read as
   U+F0B7 (item 12 above, and README, "Bullets from Symbol and Wingdings").

## Still open

- **The 73-page council packet** still fails 6 rules: artifacts inside tagged content and the reverse (14
  checks each), links outside their Link tags (18), table rows of unequal length (12) and fonts. These are the
  Acrobat-tag repairs of the work on remaining veraPDF failures (PR #25).
- **Two fonts can't be embedded** (Times New Roman Italic in one Word file, one font in the 73-page packet):
  no same-width free font. The client report says so.
- **Pictures are still most of the review:** 146 items, almost all pictures. Claude's drafts (the key on the
  server, at the owner's cost) are the remaining lever.
- **Headings in Word-tagged packets:** the 8 tagged council items have no headings; that is the work on
  headings inside author tags.
