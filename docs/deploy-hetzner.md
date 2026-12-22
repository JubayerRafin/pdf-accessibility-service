# Deploy on one Hetzner server

For later, when there is a domain and a first pilot. Nothing here has been run on a real server yet; CI runs
the same stack (without HTTPS) on every pull request: 13 PDFs and a ZIP of 5 go through upload, queue, fix,
review, download and automatic deletion.

## What runs

`deploy/compose.yaml` on one Hetzner CX33 (4 vCPU, 8 GB, CPU only):

| Service | Job | Limits |
|---|---|---|
| caddy | HTTPS for the domain; `/v1/*` to the API, everything else to the website | |
| web | the website: landing, checker, guides, upload page, review console | 512 MB |
| api | FastAPI: client routes, review routes, signed upload and download links | 768 MB |
| worker | the fix engine, one file at a time, no internet | 3 CPUs, 4 GB |
| janitor | deletes files past their date, hourly | 256 MB |
| postgres | jobs, batches, clients (no file contents) | 512 MB |
| redis | the queue | 128 MB |

Files live on the `data` volume and are deleted by date. Only Postgres needs a backup.

## First setup

1. Create the server: Hetzner Cloud, CX33, Ubuntu 24.04, your SSH key, and the Hetzner firewall allowing only
   22, 80 and 443.
2. Point the domain's A (and AAAA) record at the server's address.
3. On the server:

   ```bash
   apt-get update && apt-get install -y docker.io docker-compose-v2 git unattended-upgrades
   adduser --disabled-password deploy && usermod -aG docker deploy
   su - deploy
   git clone https://github.com/JubayerRafin/pdf-accessibility-service.git
   cd pdf-accessibility-service
   cp deploy/.env.example deploy/.env
   nano deploy/.env        # domain, PUBLIC_URL and three values from: openssl rand -hex 32
   chmod 600 deploy/.env
   docker compose -f deploy/compose.yaml --profile site up -d --build
   ```

   The first build takes a while: PyTorch, the table models and Java go into the engine image.
4. Check it: `curl https://example.org/healthz` and open `https://example.org/upload`.

## Add a pilot client

```bash
docker compose -f deploy/compose.yaml exec api /app/.venv/bin/a11y-engine pilot add "Riverside Library"
```

It prints the access link once. Send it privately (not in a public channel). `pilot list` shows clients and
`pilot revoke <id>` stops a link at once. Options: `--days 30` for a shorter link, `--files-per-day 50`.

## Review files

Open `https://example.org/review` and enter `A11Y_REVIEWER_TOKEN`. The token protects the review API. For a
second lock, add Caddy basic auth on `/review` in `deploy/Caddyfile`.

## Everyday commands

```bash
C="docker compose -f deploy/compose.yaml --profile site"
$C ps                                  # what is running
$C logs -f worker                      # follow the engine
$C restart worker                      # restart the engine (the queue keeps waiting jobs)
git pull && $C up -d --build           # update
$C exec postgres pg_dump -U a11y a11y | gzip > backup-$(date +%F).sql.gz   # database backup
```

- **Pause new orders:** set `ACCEPTING_ORDERS=false` in `deploy/.env`, then `$C up -d api`. The upload page
  shows a polite message; downloads and the checker keep working.
- **Delete a client's data on request:** `pilot revoke <id>`, then set their deletion dates to now and purge:

  ```bash
  $C exec postgres psql -U a11y -d a11y -c \
    "update jobs set expires_at = now() where client_id = '<id>'; update batches set expires_at = now() where client_id = '<id>';"
  $C exec api /app/.venv/bin/a11y-engine purge
  ```

  The deletion log (`/data/deletion-log.jsonl` in the `data` volume) records it by job number, without names.
- **A file failed with "too complex" or "took too long":** it was past a limit ([security.md](security.md)).
  The client sees a plain message and nothing else waits on it. If a bigger limit is right for that client,
  raise `A11Y_JOB_MEMORY_MB` (keep it under the worker's 4 GB) or `A11Y_JOB_TIMEOUT_S` in the worker's
  environment and ask them to send it again.
- **The worker crashed or the server restarted:** nothing to do. The janitor puts a file the worker was on back
  in line within a few minutes (twice at most) and re-queues files Redis lost; `$C logs janitor` shows it.
- **Load test before a busy day:** `python3 deploy/load_test.py --api http://127.0.0.1:8000 --access-link
  "<link>" --reviewer-token "$A11Y_REVIEWER_TOKEN" --watch files/*.pdf` (make a test client with `pilot add`
  and revoke it after).
- **Rotate secrets:** change the value in `deploy/.env` and `$C up -d`. A new `A11Y_SIGNING_SECRET` only
  invalidates links that are open at that moment.

## Picture descriptions from Claude (optional)

The worker has no internet by design. In `deploy/.env` set `ANTHROPIC_API_KEY` and
`CLAUDE_PROXY=http://egress:3128`, then start with the `claude` profile as well:

```bash
docker compose -f deploy/compose.yaml --profile site --profile claude up -d
```

The `egress` service is a small proxy from the engine image (`a11y_engine/egress.py`) that lets the worker
reach `api.anthropic.com:443` and nothing else; CI checks that it refuses any other host. Without a key, files
are still tagged and you write the descriptions in review.

Spending is capped by `CLAUDE_MAX_USD_PER_FILE` (default $1.00) and `CLAUDE_MAX_USD_PER_DAY` (default $20.00)
in `deploy/.env`; the daily total is kept in `/data/claude-spend`. Also set a monthly spend limit on the key in
the Claude Console, as a second guard. Every drafted description waits for your check in the review console
([ADR 14](decisions/0014-alt-text-drafts.md)).

## The website on Cloudflare instead

If the site is served by Cloudflare ([deploy-cloudflare.md](deploy-cloudflare.md)) and only the engine runs here: drop the `site` profile, put the API on
`api.example.org` in the Caddyfile, set `PUBLIC_URL=https://api.example.org`, add the site's address to
`A11Y_SITE_ORIGINS` and `A11Y_REVIEW_ORIGINS`, and build the site with
`NEXT_PUBLIC_ENGINE_URL=https://api.example.org`.

## Moving to Supabase later

- Database: set `A11Y_DATABASE_URL` to the Supabase Postgres address; the tables are made on start.
- Files: a `SupabaseStorage` class with the same six methods as `LocalStorage` (`engine/src/a11y_engine/storage.py`).
- Sign-in: a `ClientAuth` that checks a Supabase session and maps the user to a client
  (`engine/src/a11y_engine/clients.py`).
