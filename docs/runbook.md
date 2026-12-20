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
| `ANTHROPIC_API_KEY` | only needed once judgment steps are switched on (phase 2). Keep it in the worker's environment or a secret store, never in the repo |
| `A11Y_CLAUDE_DEFAULT_MODEL`, `A11Y_CLAUDE_STEP_MODELS` | model per judgment step, for example `{"alt_text": "claude-opus-5-5"}` |

## Run the stack in Docker

```bash
cd engine
A11Y_SIGNING_SECRET=$(openssl rand -hex 32) docker compose up --build
```

The compose file sets memory, CPU and PID limits, a read-only root file system, no Linux capabilities and a
non-root user. Docker can't limit outgoing traffic by host name, so in production the worker runs behind an
egress proxy that allows only object storage and `api.anthropic.com`.

## Process a file from the command line

```bash
cd engine
A11Y_VERAPDF_CMD=../eval/.cache/verapdf/verapdf uv run a11y-engine run my.pdf --out my-fixed.pdf
```

## Retention

Run `uv run a11y-engine purge` daily (cron). It deletes uploads, outputs and reports of jobs older than
`A11Y_OUTPUT_RETENTION_DAYS` (7) and marks the jobs expired. Originals are already deleted when a review is
recorded.

## Evaluation

```bash
eval/scripts/fetch_benchmark.sh   # 1.4 GB, CC0
make eval                         # veraPDF baseline, checker run, agreement, settings fixes
```

Results land in `eval/results/`. Update the README table with the date and dataset version after each run.
