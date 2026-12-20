# 12. Picture descriptions: AI drafts that follow alt text practice, with a money cap and a person's check

Date: 2026-12-20 · Status: accepted

**Context.** The engine could already ask Claude for alt text ([ADR 5](0005-claude-wrapper.md)), but only on
untagged files (the rebuild route), with a two-line prompt, a cap by picture count only, and no handling of API
failures: a timeout or a wrong key would have stopped the judgment stage. A picture Claude called decorative was
listed as "has no description". Pictures in already-tagged files (the repair route,
[ADR 10](0010-repair-existing-tags.md)) always got the placeholder.

**What good alt text is** (sources below):
- *Purpose, not appearance.* The same picture needs different words in different places, so the text around it
  matters (W3C WAI images tutorial, decision tree).
- *Decorative pictures* carry no information and are hidden from screen readers; in PDF that is an Artifact
  (WCAG technique PDF4). When in doubt, a picture is informative (Access Board ICT baseline, tests 6.A and 6.B).
- *Informative pictures* get a short text alternative in the Figure's /Alt (technique PDF1). No "image of",
  no file names or "image" as alt text (ICT baseline 6.A).
- *Pictures of text* carry the same words (WCAG 1.4.5; logos are the exception and get the organisation's name).
- *Complex pictures* (charts, diagrams, maps) get a short alt that names the picture and its main point, plus a
  long description with the values, trends, scales and relationships (W3C WAI complex images).
- Don't repeat the caption; say what the picture adds.

**Decision.**
- **Answer shape** (`llm/schemas.py`): picture kind (photo, logo, icon, chart, diagram, map, picture of a table,
  picture of text, screenshot, signature, decorative, other), decorative yes/no, short alt (250 characters asked,
  400 accepted), long description (complex kinds and long pictures of text only; 1,200 asked, 1,500 kept), the
  visible words, confidence, and a note for the reviewer. Every field is required; length keywords are kept out
  of the schema sent to the API and checked again with Pydantic.
- **Prompt** (`structure/judgment.py`): one rule per kind from the list above, plus: name people only when the
  text names them, never guess identity, age, gender, race or feelings; write only numbers that can be read and
  say in the note which were unclear; write in the document's language. The picture goes with the document
  title, the section heading it sits under, its caption, up to 600 characters of text before and after it in
  reading order, and how much of the page it covers. For tagged files: the file's title and the text above,
  below and over the picture. All of it inside the `<document>` data block, as before.
- **Where the words go.** The short alt and the long description are stored apart (`Block.alt`,
  `Block.alt_long`) so a reviewer edits them apart. PDF has no long-description entry that screen readers
  announce, and a PDF cannot show new visible text without changing the page, so the long description is
  written after the short alt in the same /Alt. Decorative drafts become Artifacts (the writer already
  handled the `decorative` flag). In tagged files a decorative guess is only a note to the reviewer: the
  author's Figure tag stays until a person decides.
- **Tagged files** (repair route): after the repair, pictures still on the placeholder are drafted into
  `RepairPlan.drafted_alts`, and the repair runs once more from the same input so the drafts reach the file. A
  reviewer's text always wins over a draft (`RepairPlan.apply_alt`), and drafts carry over to the reviewer's
  rewrite.
- **Every draft waits for a person.** A draft or a decorative guess is an open item until the reviewer saves
  their own text or confirms it, so a file with drafts cannot be approved unchecked. The review console marks
  each AI draft, shows the picture kind and the note, has a long-description box for complex pictures, and a
  "Yes, it is decoration" button for decorative guesses.
- **Money.** Each call is priced before it is sent: input tokens from the text length (3 characters per token,
  on the high side) and the picture size (width x height / 750 after the API's resize to 1,568 px), output
  tokens at `A11Y_CLAUDE_ESTIMATE_OUTPUT_TOKENS` (3,000). The estimate is reserved against two caps, then
  replaced by the real cost from the usage the API reports (`llm/budget.py`):
  - `A11Y_CLAUDE_MAX_USD_PER_FILE` (default $1.00) covers every Claude call for one file (alt text and the
    reading-order check share one client per file).
  - `A11Y_CLAUDE_MAX_USD_PER_DAY` (default $20.00, 0 turns it off) is shared by all workers on the machine
    through a JSON ledger per UTC day in `data_dir/claude-spend`, behind a file lock. Reserving before the call
    means two workers cannot both spend the last dollar.
  - A call that fails without usage keeps its estimate charged, since the money may have been spent. A model
    without a price (for example one a refusal fallback answered from) is priced at the dearest known price.
  - Pictures under 6 pt on a side are not sent; the same picture twice (a logo on every page) is sent once.
  When a cap is reached the remaining pictures keep the placeholder and say why (`alt_not_drafted_budget`).
- **Failures.** The SDK client gets `A11Y_CLAUDE_TIMEOUT_S` (120) and `A11Y_CLAUDE_MAX_RETRIES` (3); the SDK
  retries timeouts, 429 and 5xx answers itself. Any API error becomes a placeholder for that picture. A rejected
  key (401 or 403) stops every later call for the file. Refusals keep the server-side fallback from ADR 5.
- **Model.** Unchanged: `claude-opus-5-5` at effort `medium`, set per step in settings. Claude Haiku 5.5 is about
  40 times cheaper per token and could be tried for alt text with
  `A11Y_CLAUDE_STEP_MODELS='{"alt_text": "claude-haiku-5-5"}'`, but that is a quality decision for the owner
  after a graded comparison, not a default.

**Measured** (`eval/scripts/alt_text_eval.py`, dry mode: the real code path with a stand-in for the API, so no
key and no money; results in `eval/results/alt-text-dry.json`). 137 local files (99 unique benchmark inputs,
the 4 showcase files, 24 synthetic Word-style files, 10 corpus seeds):

| | |
|---|---|
| Files with pictures sent | 60 (28 untagged or rebuilt, 32 tagged and repaired) |
| Pictures sent | 105 (59 rebuild route, 46 repair route that got none before), 1 repeat reused, 1 too small |
| Input tokens per picture | median 1,173, 90th percentile 1,577, most 2,175 |
| Cost per picture, Opus 5.5 | $0.021 / $0.035 / $0.065 for 800 / 1,500 / 3,000 output tokens |
| Cost per file with pictures | median $0.04, most $0.41 (12 pictures) at 1,500 output tokens |
| Files over the $1 cap | 0, even at 3,000 output tokens (most: $0.77) |

Output tokens (thinking plus the answer) are not known until a real run, which is why three answer lengths are
shown. The quality of the drafts is not measured yet: the live mode (`--live --max-usd 2`) writes every draft
with its kind and note to a JSON file for a person to grade, and needs `ANTHROPIC_API_KEY`.

**Consequences.** Tests (`engine/tests/test_alt_text.py`, `test_llm.py`, `test_judgment.py`) use a fake client:
CI never needs the key or the network. The output is still only as good as the reviewer's check; drafts are
never the final word, and nothing here makes a file "compliant".

**Sources.** W3C WAI, [An alt Decision Tree](https://www.w3.org/WAI/tutorials/images/decision-tree/) and
[Complex Images](https://www.w3.org/WAI/tutorials/images/complex); WCAG techniques
[PDF1](https://www.w3.org/WAI/WCAG22/Techniques/pdf/PDF1) and [PDF4](https://www.w3.org/WAI/WCAG22/Techniques/pdf/PDF4);
U.S. Access Board, [ICT Baseline: images in documents](https://ictbaseline.access-board.gov/document-baselines/06ImagesDocs).
