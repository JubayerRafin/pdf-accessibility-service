# The "See it work" page

`/see-it-work` lets a visitor pick a real public PDF, press play and hear what a screen reader gets from it
before and after the fix. It runs from saved files only: no engine, no server, no account.

## What is on the page, and where it comes from

| On the page | Made by |
|---|---|
| Fixed PDFs | the engine, then the corrections in `CORRECTIONS` in `eval/scripts/see_it_work.py` |
| Words | the PDF itself: the text each tag holds, or, in a file without tags, the text PDFium (Chrome's PDF reader) gives, line by line |
| Announcements ("Heading level 1", "List with 6 items", "Blank") | the file's tags, by the rules in `spoken_lines`, the same for both versions |
| Voice | Kokoro-82M, voice `af_heart`, on a CPU |
| Scores and failed rules | the site's own checker and veraPDF 1.30.4 (PDF/UA-1), on both versions |
| "No pixel changed" | every page of both versions rendered at 72 dpi and compared |
| Titles, "Listen for" and the check by a person | written by hand in `apps/web/src/lib/see-it-work.ts` |

It is not a recording of NVDA, JAWS or VoiceOver, and the page says so. Real screen readers differ in wording,
and some guess at structure in a file without tags.

The three files are the ones in `docs/showcase` whose fixed version has nothing left open. The Clerk report is
left out: its letterhead and signature are pictures that still need a person's description.

## Before it goes live: the check by a person

Each file has `personChecked: null` in `apps/web/src/lib/see-it-work.ts`, and the page then says "Waiting for a
person's check" beside it. Open the fixed PDF, read it from start to end (with a screen reader if you can), and compare it
with the page. When it is right, set the date, for example `personChecked: "January 3, 2027"`.

## Why saved sound files

The browser's own speech (`speechSynthesis`) depends on the voices installed on each device: some office
computers and phones have none, and pausing isn't reliable. A saved file sounds the same everywhere.

The player fetches the file and plays it with Web Audio instead of an `<audio>` element. Cloudflare's static
files don't answer range requests, and Safari wants those before it plays an `<audio>` source.

## Make it again

```bash
make install && make verapdf
engine/.venv/bin/python eval/scripts/see_it_work.py build --verapdf eval/.cache/verapdf/verapdf

uv venv voice && uv pip install --python voice/bin/python kokoro-onnx soundfile
# model.onnx and voices/af_heart.bin from huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX
voice/bin/python eval/scripts/see_it_work_voice.py --model model.onnx --voice af_heart.bin
```

Run both: the first writes the words, the second adds the sound and the time each line starts. The voice takes
about 10 minutes on 4 cores.

## Licences

- PDFs: works of the U.S. Government, public domain ([sources](showcase/sources.json)).
- Kokoro-82M model and voices: Apache-2.0, which allows commercial use. Its makers say that it was trained only
  on permissive or non-copyrighted audio. `kokoro-onnx` (MIT) is used to make the files and isn't shipped.
