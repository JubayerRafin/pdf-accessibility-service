# Runbook

## Run locally

```bash
make install          # pnpm install + uv sync
make verapdf          # downloads veraPDF 1.30.4 into eval/.cache (needs Java 17+ and Maven)
make dev              # website on :3000, engine API on :8000
```

The engine reads settings from `A11Y_*` environment variables (see `engine/src/a11y_engine/config.py`).
The important ones:

| Variable | What it is |
|---|---|
| `A11Y_SIGNING_SECRET` | long random secret for signed upload and download URLs (required in production) |
| `A11Y_DATABASE_URL` | `sqlite:///./var/jobs.db` locally; a Supabase Postgres URL in production (`uv sync --extra postgres`) |
| `A11Y_REDIS_URL` | Redis for the RQ queue |
| `A11Y_VERAPDF_CMD` | the veraPDF command, for example `eval/.cache/verapdf/verapdf` |
| `A11Y_EMBED_FONTS` | `true` (default): embed same-width free fonts for fonts a file doesn't carry. Needs the packages `fonts-liberation fonts-crosextra-carlito fonts-crosextra-caladea` (in the engine image; `sudo apt-get install` them on Debian or Ubuntu). Without them the step only reports the fonts it couldn't embed |
| `A11Y_FONT_DIRS` | where to look for those fonts (default `/usr/share/fonts` and `/usr/local/share/fonts`; separate several with `:`) |
| `ANTHROPIC_API_KEY` | turns on the judgment steps (alt text drafts, reading-order check). Without it files are still tagged and the reviewer writes the alt text. Keep it in the worker's environment or a secret store, never in the repo |
| `A11Y_CLAUDE_ENABLED` | force the judgment steps on or off; unset means "on when the key is set" |
| `A11Y_CLAUDE_DEFAULT_MODEL`, `A11Y_CLAUDE_STEP_MODELS` | model per judgment step, for example `{"alt_text": "claude-opus-5-5", "reading_order": "claude-sonnet-5-5"}` |
| `A11Y_CLAUDE_MAX_FIGURES` | alt text drafts per file (40), to cap cost on picture-heavy files |
| `A11Y_CLAUDE_MAX_USD_PER_FILE` | spending cap for all Claude calls on one file, in US dollars (default `1.00`). Each call is priced before it is sent; one that would pass the cap is not sent and the picture keeps its placeholder ([ADR 12](decisions/0012-alt-text-drafts.md)) |
| `A11Y_CLAUDE_MAX_USD_PER_DAY` | spending cap per UTC day for the whole machine, shared by every worker through `data_dir/claude-spend` (default `20.00`; `0` turns it off). Set it below the monthly limit you set on the key in the Claude Console |
| `A11Y_CLAUDE_ESTIMATE_OUTPUT_TOKENS` | output tokens assumed when a call is priced before it is sent (default `3000`); the real cost replaces the estimate once the answer comes back |
| `A11Y_CLAUDE_TIMEOUT_S`, `A11Y_CLAUDE_MAX_RETRIES` | per-request timeout (120 s) and retries (3) for the Claude SDK; failed pictures keep the placeholder |
| `A11Y_CLAUDE_MIN_FIGURE_PT` | pictures smaller than this on a side (6 pt) are not sent |
| `A11Y_REVIEWER_TOKEN` | long random token for the review console and review API. Empty turns review off (503) |
| `A11Y_REVIEW_ORIGINS` | where the review console is served from, for CORS, for example `["https://example.org"]` |
| `A11Y_TABLES_ENABLED` | tag tables (default on); off leaves table text as paragraphs |
| `A11Y_TABLE_DETECTOR` | `docling` (default: Docling fast mode, SLANet-plus for what it can't take) or `slanet-plus` (the light reader alone) |
| `A11Y_TABLE_MODELS_DIR` | folder with Docling's table models; the image sets `/app/models` and fills it at build time. Locally: `uv run a11y-engine fetch-table-models ~/.cache/a11y-table-models` once (about 500 MB from Hugging Face), then set this to that folder |
| `A11Y_TABLE_THREADS` | CPU threads for the table models (3) |
| `A11Y_TABLE_DOCLING_MIN_FREE_MB`, `A11Y_TABLE_DOCLING_BUDGET_S` | below this much free memory (1500), or past this many seconds on one file (240), pages go to SLANet-plus |

The website reads `NEXT_PUBLIC_ENGINE_URL` (default `http://localhost:8000`) so that only the `/review` page may
connect to the engine.

## Run the stack in Docker

```bash
cd engine
A11Y_SIGNING_SECRET=$(openssl rand -hex 32) docker compose up --build
```

The compose file sets memory, CPU and PID limits, a read-only root file system, no Linux capabilities and a
non-root user. Docker can't limit outgoing traffic by host name, so in production the worker runs behind an
egress proxy that allows only object storage and `api.anthropic.com`. The table models are inside the image,
so the worker needs no access to Hugging Face at run time.

Sizing: one worker runs one job at a time and is limited to 3 CPUs and 4 GB, which fits a 4 vCPU, 8 GB server
with the API and Redis. The table models peak at 2 to 2.5 GB and veraPDF at about 1 GB. Each job loads the table
models first (about 6 s). The image is about 6 GB on disk (1.7 GB compressed), most of it PyTorch, the models
and Java.

## Process a file from the command line

```bash
make verapdf                    # once
make fix PDF=path/to/my.pdf     # writes path/to/my-fixed.pdf and path/to/my-plan.json
```

or directly:

```bash
cd engine
A11Y_VERAPDF_CMD=../eval/.cache/verapdf/verapdf uv run a11y-engine run my.pdf \
  --out my-fixed.pdf --plan-out my-plan.json
```

The command prints every stage as JSON: what the layout step found, the tags written, the font maps added,
veraPDF before and after, and the zero-change evidence (`pages_with_changed_content` and
`pages_rendering_differently` must both be empty). The plan lists each block with its role, reading order and
any item a person still has to check; figures carry "Description needed" until someone writes the alt text.
Files that already have tags, have form fields or are scans get the settings fixes only, and the layout stage
says why.

## Review a file

Set `A11Y_REVIEWER_TOKEN`, start the API and the website, open `http://localhost:3000/review`, enter the token.
The console walks each waiting file through regions, reading order, headings, title and language, figures, and
a final check. Every saved step writes the file again from the untouched original and validates it. Approval is
refused while a picture has no description or a flagged item is unchecked.

## Retention

Run `uv run a11y-engine purge` daily (cron). It deletes uploads, outputs and reports of jobs older than
`A11Y_OUTPUT_RETENTION_DAYS` (7) and marks the jobs expired. Originals are already deleted when a review is
recorded.

## Evaluation

```bash
eval/scripts/fetch_benchmark.sh   # 1.4 GB, CC0
make eval                         # veraPDF baseline, checker run, agreement, settings fixes, structure
```

Results land in `eval/results/`. Update the README table with the date and dataset version after each run.

The synthetic Word-style set in `eval/datasets/synthetic/` is committed. To make it again (needs LibreOffice):
`engine/.venv/bin/python eval/scripts/make_synthetic.py`. The README picture of what the engine finds comes from
`engine/.venv/bin/python eval/scripts/render_structure_demo.py` (run from `engine/` with `uv run python`).
