# 12. Online flow for pilot clients: access links, batches, review gate, deletion by date

Date: 2026-12-20 · Status: accepted

**Context.** Pilot clients need to send files and get them back without email attachments, before there are
accounts or payments. Everything has to run on one CPU server (Hetzner CX33: 4 vCPU, 8 GB) and move to
Supabase later without a rewrite.

**Decision.**

- **Access link instead of accounts.** `a11y-engine pilot add "Name"` makes a client and prints a link
  `https://site/upload#access=pk_...`. The code sits after `#`, so it never reaches a server log; the page
  takes it and removes it from the address bar. Only its SHA-256 hash is stored. Links expire (60 days by
  default) and can be revoked at once. `ClientAuth` is the seam for Supabase Auth later.
- **Batches.** Each send is a batch. A client sees only its own batches and files; every route checks the
  owner, and the plain `/v1/jobs` routes refuse a client's files. Upload links are recorded per batch
  (`upload_slots`), so one client can't register another's upload, and unfinished uploads can be found and
  deleted.
- **Files.** Uploads go through signed, expiring links (the `Storage` interface), so Supabase Storage can
  replace local disk. The server decides by the first bytes, never the name. ZIPs are read with limits on
  entries (500), each file (50 MB), the total (500 MB) and the compression ratio (100:1); only PDF entries are
  taken, links and system files are skipped, and nothing is ever run. Names are cleaned and kept only to show
  them back and to name downloads.
- **Queue.** RQ on Redis with one worker: one file at a time, 3 CPUs, 4 GB, as the table models need. The
  client sees its place in line and the step the engine is on.
- **Review gate.** Downloads unlock only after a person approves the file in the existing review console.
  Originals are deleted as soon as the review is recorded.
- **Report.** Each fixed file gets a plain-language page: what changed, the automated checks before and after,
  that the pages look the same, what a person still has to check, and when the files are deleted. It never
  says the file meets a law or standard. The batch ZIP holds every fixed file, its report and a summary.
- **Deletion by date.** Every file gets a deletion date at upload (`A11Y_OUTPUT_RETENTION_DAYS`, 7 by default).
  A janitor service runs `a11y-engine purge` hourly and appends to a deletion log that names jobs, never files.
- **Limits.** Files per batch (50), per client per day (200), batches per day (50), API calls per client and
  wrong codes per address per minute (in memory, enough for one API process), and a pause switch
  (`A11Y_ACCEPTING_ORDERS=false`).
- **Training.** Files are never used to train models; the engine has no code path that keeps or sends them
  anywhere but the review console and, when a key is set, the judgment steps of the Claude API.

**Consequences.** No sign-up, password or email is needed for a pilot. A leaked link gives access to that
client's files until it is revoked or expires, which is why links expire and files are deleted by date. A
second API process would need the Redis-backed limiter. Accounts, payments and Supabase come later behind the
same interfaces.
