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
| `A11Y_EMBED_FONTS` | `true` (default): embed same-width free fonts for fonts a file doesn't carry. Needs the packages `fonts-liberation fonts-crosextra-carlito fonts-crosextra-caladea fonts-urw-base35` (Gelasio, for Georgia, ships with the engine) (in the engine image; `sudo apt-get install` them on Debian or Ubuntu). Without them the step only reports the fonts it couldn't embed |
| `A11Y_FONT_DIRS` | where to look for those fonts (default `/usr/share/fonts` and `/usr/local/share/fonts`; separate several with `:`) |
| `ANTHROPIC_API_KEY` | turns on the judgment steps (alt text drafts, reading-order check). Without it files are still tagged and the reviewer writes the alt text. Keep it in the worker's environment or a secret store, never in the repo |
| `A11Y_CLAUDE_ENABLED` | force the judgment steps on or off; unset means "on when the key is set" |
| `A11Y_CLAUDE_DEFAULT_MODEL`, `A11Y_CLAUDE_STEP_MODELS` | model per judgment step, for example `{"alt_text": "claude-opus-5-5", "reading_order": "claude-sonnet-5-5"}` |
| `A11Y_CLAUDE_MAX_FIGURES` | alt text drafts per file (40), to cap cost on picture-heavy files |
| `A11Y_CLAUDE_MAX_USD_PER_FILE` | spending cap for all Claude calls on one file, in US dollars (default `1.00`). Each call is priced before it is sent; one that would pass the cap is not sent and the picture keeps its placeholder ([ADR 14](decisions/0014-alt-text-drafts.md)) |
| `A11Y_CLAUDE_MAX_USD_PER_DAY` | spending cap per UTC day for the whole machine, shared by every worker through `data_dir/claude-spend` (default `20.00`; `0` turns it off). Set it below the monthly limit you set on the key in the Claude Console |
| `A11Y_CLAUDE_ESTIMATE_OUTPUT_TOKENS` | output tokens assumed when a call is priced before it is sent (default `3000`); the real cost replaces the estimate once the answer comes back |
| `A11Y_CLAUDE_TIMEOUT_S`, `A11Y_CLAUDE_MAX_RETRIES` | per-request timeout (120 s) and retries (3) for the Claude SDK; failed pictures keep the placeholder |
| `A11Y_CLAUDE_MIN_FIGURE_PT` | pictures smaller than this on a side (6 pt) are not sent |
| `A11Y_REVIEWER_TOKEN` | long random token for the review console and review API. Empty turns review off (503) |
| `A11Y_REVIEW_ORIGINS` | where the review console is served from, for CORS, for example `["https://example.org"]` |
| `A11Y_OUTPUT_RETENTION_DAYS` | days after upload when every file of a job is deleted (7) |
| `A11Y_ACCEPTING_ORDERS` | `false` refuses new batches with `A11Y_PAUSE_MESSAGE`; downloads keep working |
| `A11Y_SITE_URL`, `A11Y_SITE_ORIGINS` | the website's address (access links point at `/upload`) and its origin for CORS |
| `A11Y_MAX_FILES_PER_BATCH`, `A11Y_FILES_PER_DAY`, `A11Y_BATCHES_PER_DAY` | limits per batch and per client (50, 200, 50) |
| `A11Y_MAX_ZIP_BYTES`, `A11Y_MAX_ZIP_UNCOMPRESSED_BYTES`, `A11Y_MAX_ZIP_ENTRIES`, `A11Y_MAX_ZIP_RATIO` | ZIP limits (200 MB, 500 MB, 500, 100:1) |
| `A11Y_RATE_PER_MINUTE`, `A11Y_AUTH_FAILURES_PER_MINUTE` | API calls per client, wrong access codes per address (120, 10) |
| `A11Y_ANONYMOUS_JOBS` | `true` opens the plain `/v1/uploads` and `/v1/jobs` routes without an access link (local use only) |
| `A11Y_TABLES_ENABLED` | tag tables (default on); off leaves table text as paragraphs |
| `A11Y_TABLE_DETECTOR` | `docling` (default: Docling fast mode, SLANet-plus for what it can't take) or `slanet-plus` (the light reader alone) |
| `A11Y_TABLE_MODELS_DIR` | folder with Docling's table models; the image sets `/app/models` and fills it at build time. Locally: `uv run a11y-engine fetch-table-models ~/.cache/a11y-table-models` once (about 500 MB from Hugging Face), then set this to that folder |
| `A11Y_TABLE_THREADS` | CPU threads for the table models (3) |
| `A11Y_TABLE_DOCLING_MIN_FREE_MB`, `A11Y_TABLE_DOCLING_BUDGET_S` | below this much free memory (1500), or past this many seconds on one file (240), pages go to SLANet-plus |
| `A11Y_OCR_ENABLED` | read scanned pages (default on); off leaves scans untagged, with the reason |
| `A11Y_OCR_MODELS_DIR` | folder with the OCR models; the image sets `/app/ocr-models` and fills it at build time. Locally: `uv run a11y-engine fetch-ocr-models ~/.cache/a11y-ocr-models` once (about 50 MB, checked by checksum), then set this to that folder |
| `A11Y_OCR_LANGUAGES` | Tesseract languages a file may be in (`eng+spa`); the first scanned page picks one. Each needs its model file in the folder above |
| `A11Y_OCR_THREADS`, `A11Y_OCR_HYBRID_BELOW`, `A11Y_OCR_BUDGET_S` | CPU threads (3); Tesseract confidence under which PaddleOCR reads the page again (0.92); seconds of reading per file before the remaining scanned pages are left for the reviewer (420) |

The website reads `NEXT_PUBLIC_ENGINE_URL` (default `http://localhost:8000`) so that only the `/review` page may
connect to the engine.

Set `NEXT_PUBLIC_SITE_URL` to the public address (for example `https://example.org`, no trailing slash) when the
site is built for launch. Canonical links, the sitemap, `robots.txt` and the guides' structured data use it; the
default is `http://localhost:3000`.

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
Scanned pages get an invisible OCR text layer first and are then tagged like other pages; the plan marks
where the reading is uncertain. Untagged files with form fields get the settings fixes only, and the layout
stage says why.

## Review a file

Set `A11Y_REVIEWER_TOKEN`, start the API and the website, open `http://localhost:3000/review`, enter the token.
The console walks each waiting file through regions, reading order, headings, title and language, figures, and
a final check. Every saved step writes the file again from the untouched original and validates it. Approval is
refused while a picture has no description or a flagged item is unchecked.

Under the queue, "Clients waiting to hear from you" lists every failed run and every file that was not
released, with the client's name and the reason. Each of those clients was told someone would contact them, so
check this list whenever you open the console (`GET /v1/review/attention` gives the same list).

## Online flow for pilot clients

```bash
cd engine
uv run a11y-engine pilot add "Riverside Library"   # prints the access link once
uv run a11y-engine pilot list
uv run a11y-engine pilot revoke <id>
uv run rq worker pdf                                 # the worker (needs Redis)
```

The client opens the link, which lands on `/upload` and signs them in. They send PDFs or a ZIP of PDFs, follow
each file through the queue, and download the fixed files, a report per file and a ZIP of the batch once a
person approves them in the review console. [ADR 12](decisions/0012-online-flow.md) explains the choices;
[deploy-hetzner.md](deploy-hetzner.md) is the server runbook.

Check a running stack end to end (upload, queue, fix, review, download; standard library only):

```bash
python3 deploy/smoke_test.py --api http://127.0.0.1:8000 --access-link "<link>" \
  --reviewer-token "$A11Y_REVIEWER_TOKEN" docs/showcase/before/*.pdf --zip reference/pdf-a11y-prototype/samples/[1-5]*.pdf
```

### Messages when a batch is done

The janitor (`a11y-engine purge`) checks every minute for batches whose every file is approved, not released or
failed, and sends the client one plain-text message: how many files are ready, how many a person held back or
the engine couldn't fix ("we will contact you"), the upload page's address and the deletion date. It holds no
access code and no download link. Nothing is sent until the server has an SMTP server (`A11Y_SMTP_HOST`,
`A11Y_SMTP_FROM`, and usually `A11Y_SMTP_USER` and `A11Y_SMTP_PASSWORD`; in Docker, `SMTP_*` in `deploy/.env`)
and the client has an address. A batch that finished more than a day before is marked without a message, so
turning this on sends no old news. A message that fails is tried again next minute.

```bash
uv run a11y-engine pilot add "Riverside Library" --email clerk@riverside.example
uv run a11y-engine pilot email <id> clerk@riverside.example   # or: none
uv run a11y-engine notice-test you@example.org                 # checks the SMTP settings
```

## Limits, crashes and load

Every file runs in a child process with its own limits ([ADR 17](decisions/0017-limits-and-isolation.md),
[security.md](security.md)): `A11Y_JOB_TIMEOUT_S` (900) and `A11Y_JOB_MEMORY_MB` (3200) for the worker's job,
`A11Y_REVIEW_TIMEOUT_S` / `A11Y_REVIEW_MEMORY_MB` (300 / 1200) for a reviewer's edit, `A11Y_RENDER_TIMEOUT_S` /
`A11Y_RENDER_MEMORY_MB` (30 / 600) for a page picture. Intake refuses, with a reason the client sees, pages over
`A11Y_MAX_PAGE_SIDE_PT` (14400, 200 inches), more than `A11Y_MAX_CONTENT_MB_PER_PAGE` (64) or
`A11Y_MAX_CONTENT_MB_TOTAL` (512) MB of drawing instructions, a picture over `A11Y_MAX_IMAGE_MB` (1024) once
opened, and more than `A11Y_MAX_OBJECTS` (1,000,000) objects.

If the worker dies mid-file, nothing needs doing by hand: the janitor (`purge --every 3600`, which checks the
queue every `--recover-every` 60 seconds) puts the file back in line once RQ shows no live worker on it
(`A11Y_STUCK_AFTER_S`, 120, after its last update), and fails it plainly the second time
(`A11Y_JOB_ATTEMPTS`, 2). Files Redis lost go back in line after `A11Y_LOST_AFTER_S` (600). To see what it did:
`docker compose -f deploy/compose.yaml logs janitor`.

Clients take turns: every file puts one RQ job in line, and whichever RQ job a worker picks up runs the file whose
turn it is, one file per client in turn, the client served longest ago first, each client's files oldest first
(`fair_order` in [`jobs.py`](../engine/src/a11y_engine/jobs.py)). A town that sends 200 files at once can't hold
back another town's single file, and the position a client sees on the upload page counts in that order. A file
records which RQ job carried it, so the janitor asks about that RQ job when it looks for a dead worker. An RQ job
that finds nothing left in line ends at once ("skipped" in the worker log).

Load test a running stack (several clients at once, standard library only; `--watch` samples memory when run on
the server):

```bash
python3 deploy/load_test.py --api http://127.0.0.1:8000 --access-link "<link 1>" --access-link "<link 2>" \
  --reviewer-token "$A11Y_REVIEWER_TOKEN" --watch --out load.json files/*.pdf
```

## Logs

Signed upload and download links work for anyone who has them until they expire (an hour for a download), so
no log holds one. The engine drops the signature from every line it writes, uvicorn's access log included
([`logs.py`](../engine/src/a11y_engine/logs.py)), and Caddy replaces `sig` and `expires` in its own access log
and leaves out the Referer header ([Caddyfile](../deploy/Caddyfile)). Request bodies and file names are never
logged. CI runs the whole stack and fails if a signature turns up in the API's or Caddy's log.

## Retention

Every file gets a deletion date when it is uploaded: `A11Y_OUTPUT_RETENTION_DAYS` (7) later. The janitor
service runs `a11y-engine purge --every 3600`; without Docker, run `uv run a11y-engine purge` hourly from cron.
It deletes uploads, fixed files, plans, reports and batch ZIPs past their date, upload links nobody
finished, files nothing points at any more and work folders a killed process left behind, marks the jobs
expired, and appends one line per job to `deletion-log.jsonl` in the data folder (job,
batch and client numbers; never file names). Originals are deleted sooner, when the review is recorded.

## Inventory of a town's PDFs

Before a town sends anything, list what is on its website and how far each file is from being usable with a
screen reader. Run it on your own machine or the server; it reads only public pages, one request a second, and
respects robots.txt:

```bash
uv run a11y-engine inventory --sitemap https://www.example-town.gov/sitemap.xml \
  --page https://www.example-town.gov/agendas --out inventory/example-town --site "Example Town"
```

It writes `inventory.html` (an accessible page to send with an offer), `inventory.csv` and `inventory.json`:
for each PDF its kind (agenda, minutes, ordinance, form, ...), pages, whether it has tags, a title and a
language, how many pages are scans, its date, and a plain verdict. Files dated before `--compliance-date`
(default 2027-04-26; check the date for the town's size) are marked: kept only for reference, unchanged and in an
area marked as archived, they may fall under the ADA Title II archive exception, which is the town's decision.
It never calls a file "compliant". Limits: `--max-files` (500), `--max-mb` (50), `--delay` (1 s). Each file is
read in a limited child process; addresses on private networks are refused.

## Every PDF on a client's website

`crawl` finds the PDFs a website links to from its address alone (ADR 21): robots.txt and its sitemaps, then the
site's own pages from the home page, one request a second or slower if the site asks. Links without `.pdf` (a
CivicPlus `/DocumentCenter/View/123/Name`) are asked once what they are. Nothing is signed in to and no form is
sent.

```bash
uv run a11y-engine crawl www.example-town.gov --out crawl/example-town
```

It writes `pdfs.txt` (one address a line), `pdfs.csv` (the page that links each file, the link's words, how it
was recognised), `other-documents.csv` (Word, Excel, PowerPoint) and `crawl.json` (the summary, the limit that
stopped it, errors). PDFs on other sites are listed but left out; the summary names their hosts. If one is the
town's own agenda system, crawl again with `--pdfs-from agendas.vendor.com`. Limits: `--max-pages` (2,000),
`--max-pdfs` (2,000), `--max-depth` (20 clicks), `--max-minutes` (60), `--delay` (1 s); `--also-host` for
another host that is the same site, `--subdomains` to walk them too, `--contact` to tell site owners how to
reach you.

Then, with the town's agreement on what to fix:

```bash
# the inventory report from the same list
uv run a11y-engine inventory --urls-file crawl/example-town/pdfs.txt --out inventory/example-town
# ZIPs for the upload page, one per batch (50 files, 200 MB)
uv run a11y-engine batch-from-list crawl/example-town/pdfs.txt --out crawl/example-town --zip
# or straight into a pilot client's batches on the server (run where the engine's settings are)
uv run a11y-engine batch-from-list crawl/example-town/pdfs.txt --out crawl/example-town --client CLIENT_ID
```

Cut `pdfs.txt` down first to send only some files. The fetch keeps only real PDFs, drops copies of a file
already kept, and writes `fetched.csv` with each address's result. With `--client`, files over the client's
daily limits go to `left-over.txt`; run `batch-from-list` on it another day. `inventory --crawl SITE` does the
crawl and the inventory in one run.

## Evaluation

```bash
eval/scripts/fetch_benchmark.sh   # 1.4 GB, CC0
make eval                         # veraPDF baseline, checker run, agreement, settings fixes, structure
```

Results land in `eval/results/`. Update the README table with the date and dataset version after each run.

The synthetic Word-style set in `eval/datasets/synthetic/` is committed. To make it again (needs LibreOffice):
`engine/.venv/bin/python eval/scripts/make_synthetic.py`. The README picture of what the engine finds comes from
`engine/.venv/bin/python eval/scripts/render_structure_demo.py` (run from `engine/` with `uv run python`).
