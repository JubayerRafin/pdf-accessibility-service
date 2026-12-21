# 18. Same picture, same description: a fingerprint of how a picture looks, and the reviewer picks the copies

Date: 2026-12-21 · Status: accepted

**Context.** In the pilot review, 23 of the batch's 26 open items were pictures with no description, and many
were the same picture again: a city seal on every agenda, a department logo on every notice, a signature on
every letter. A reviewer wrote the same words for each copy. Describing a picture once for the whole batch is
the cheapest way to shorten review.

**Options.**

| Option | Finds | Misses | Wrong |
|---|---|---|---|
| Same image stream bytes | the copies one program wrote into one file | a logo that Word, Acrobat or a scanner encoded again | never |
| **What the picture looks like on the page: shape, a 64-bit light and dark hash, 16 average colours** | **the same picture at any size, re-encoded, drawn as vectors or inside a scan** | a picture cut off at a different edge, or with other text drawn over it | a different picture that looks alike from afar (two letterheads with other names) |
| Ask Claude whether two pictures are the same | most | some | some; costs money on every pair and sends pictures out |

**Decision.**

- **A fingerprint per picture** ([`pictures.py`](../../engine/src/a11y_engine/pictures.py)), taken from the
  original file as PDFium draws it, so embedded images, drawn figures and scans are treated alike. Two pictures
  match when their width to height differs by at most 8%, at most 6 of 64 light and dark bits differ, and their
  4 x 4 average colours differ by at most 16 of 255 on average. A picture that is nearly one flat colour, or
  smaller than 8 pt, gets no fingerprint. When the plan holds the words drawn inside both pictures, those words
  must agree too. The fingerprint holds no picture and can't be turned back into one.
- **Where the engine looks:** the pictures of the file under review and of the same client's other files that are
  still stored (waiting for review or approved). Never another client's file. Fingerprints are computed once
  per file, in the limited child of [ADR 17](0017-limits-and-isolation.md), and kept with the plan; they are
  deleted with it.
- **A person always decides.** Nothing is copied by itself. The console shows each copy with its own picture;
  the reviewer unticks any that is a different picture or needs other words where it stands, then copies. A
  picture with no description shows the description written for a copy elsewhere, with a button to use it. The
  engine checks every target again (same client, still waiting for review, the same picture, not described
  yet) and writes each file again from its original, as any other edit does. Decoration is copied as
  decoration; a repaired file has no decoration flag, so that copy is left to the reviewer.

**Measured** on the 159 government PDFs of [usgpo/innovation](https://github.com/usgpo/innovation) at f62ac265
(2,378 embedded pictures, 2,285 with a fingerprint, 37 s on one CPU core), with
[`same_picture_eval.py`](../../eval/scripts/same_picture_eval.py), results in
[`same-picture.json`](../../eval/results/same-picture.json). Of 12,323 pairs called the same, 4,244 are the same
image stream and 5,423 a re-encoded copy with the same pixels. A person looked at 40 of the remaining distinct
pairs, drawn at random: 32 were the same picture to a reader (a logo in another colour or size, the same
signature, the same photo cut differently) and 8 were not (two letterheads naming other people, two different
photos of a bill signing, two flow diagrams, two website screenshots). That puts about 96% of suggested copies
on the same picture, which is why each copy stays a choice the reviewer ticks. Allowing 8 or 10 differing bits
found 1.6% or 4.7% more same-stream pairs and added more pairs of different pictures, so 6 stays.

61% of the pairs that share an image stream are found. Most of the rest are not the same picture to a reader:
the same background image behind different slide text, or a logo whose placement is clipped differently.

**Consequences.** Review gets shorter with every repeated picture; the description of a picture shown in many
files is written once and stays consistent. The words chosen for one place may not suit another (a photo
reused in a different story), so the console says to untick those. Files of different clients are never
compared.
