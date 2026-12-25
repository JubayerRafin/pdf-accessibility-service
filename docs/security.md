# Security and reliability

What a pilot client's file can do to the service, what stops it, and the test that proves it. The engine's
tests are in `engine/tests/test_hardening.py` (hostile files made by `engine/tests/hostile.py`), the checker's in
`apps/web/test/safety.test.ts`. Decision: [ADR 17](decisions/0017-limits-and-isolation.md).

## Who can send what

| Way in | Who | Limits |
|---|---|---|
| Checker on the website | anyone | the file never leaves the visitor's device; 100 MB; the safety checks below; a minute without progress stops it |
| `/v1/client/*` | a pilot client with an access link (hash stored, expires, revocable) | 50 MB per PDF, 200 MB per ZIP (500 entries, 500 MB unpacked, 100:1 per entry), 500 pages, 50 files per batch, 200 files and 50 batches a day, 120 calls a minute, 10 wrong codes a minute per address |
| Signed upload link | whoever holds it, for 15 minutes | one file, once: the link dies when the file is registered, and a second request for the same link is refused |
| Review console | the reviewer token (24+ characters on a server) | |
| `/v1/uploads`, `/v1/jobs` | nobody on a server | off unless `A11Y_ANONYMOUS_JOBS=true`, which the server refuses to start with |

## Hostile and broken files

Every step that reads a client's file runs in a child process ([`sandbox.py`](../engine/src/a11y_engine/sandbox.py))
with a wall-time limit and a memory limit read from `/proc` (the child, veraPDF's Java and anything else it
started), no core dumps, a cap on the size of any file it writes and on open files, in its own session so one
kill stops everything it started. That covers the worker's job (900 s, 3,200 MB), a reviewer's edit (300 s,
1,200 MB) and each page picture in the review console (30 s, 600 MB). Before any heavy reader opens the file,
intake ([`pdf/safety.py`](../engine/src/a11y_engine/pdf/safety.py)) checks the file's own numbers and measures how
far its drawing instructions inflate, chunk by chunk, without keeping them.

Measured on 2026-12-20 on a 4-core machine, the engine as it was on `main` before this change ("before") and
after it. Each file is a few KB to 3.4 MB on disk.

| File | Before | After (engine) | After (checker) |
|---|---|---|---|
| Page that inflates to 2 GB of zeros (2 MB file) | still running after 400 s at 4.1 GB: the 4 GB worker container would be killed | refused at intake in under a second: "too complex" | refused in 1.2 s (was over 6 GB) |
| 40 million drawing operators on one page | veraPDF failed after 9 s at 1.2 GB | refused at intake | refused in 1.1 s (was over 6 GB) |
| 60,000 × 60,000 pixel picture (3.6 GB opened) | went through | refused at intake: "a picture takes 3,433 MB" | refused in 0.9 s (was over 6 GB) |
| Page 14,400 inches square | stage crashed on a MemoryError | refused at intake: "larger than 200 inches" | refused |
| Arrays and dictionaries nested 50,000 to 100,000 deep | 0 pages, then veraPDF failed | refused: "no pages we could read" | "can't be read" |
| Page tree that contains itself; garbage after the header | refused: damaged | refused: damaged | "can't be read" |
| Cross-reference tables that point at each other; file cut in half | veraPDF failed | repaired by qpdf first, then fixed; the report says so | scored |
| 1.5 million objects (15 MB) | 17 s, 2.2 GB | refused over 1 million objects | scored in 33 s |
| Form that draws itself forever | went through | goes through (readers stop the loop) | scored |
| Scripts, a launch action, an attached file, an XFA form | went through silently | goes through; the reviewer and the client report are told, nothing is run or removed | scored |
| User password / owner password only / HTML in front of the PDF header | refused / fixed / fixed | the same | the same |
| Anything the checks miss, past 900 s or 3,200 MB | worker killed, job stuck at "running" | the child is killed, the file fails with plain words, the worker takes the next file | a minute without progress stops the worker |

On the 868 benchmark files the new intake checks refused none, flagged 20 with active content and repaired 2
(slowest check 0.02 s). The checker's agreement with veraPDF stayed at 97.3% and its speed the same.

**Active content** (scripts, launch and submit actions, attached files, rich media, XFA) is the author's, so the
engine leaves it in and runs none of it; the review console's page pictures come from PDFium with no scripting.
The reviewer is told not to open such a file in a desktop reader with scripts allowed.

## Crashes and lost work

| What happens | What the service does | Test |
|---|---|---|
| The worker or its job is killed (out of memory, restart, power) | the janitor, every minute, finds the file left running longer than a job may take and puts it back in line; a second death fails it plainly ("interrupted") | `test_recovery_puts_a_dead_workers_job_back_then_stops` |
| A worker is slow but alive | left alone while RQ still has it | `test_recovery_leaves_a_slow_job_alone` |
| Redis loses the queue (flushed, lost its file) | files still queued in the database after 10 minutes go back in line | `test_recovery_puts_back_what_redis_lost` |
| Two workers take the same file | the database lets only one move it from queued to running | `test_a_job_is_taken_once` |
| A bug anywhere around the pipeline | the file fails with plain words; no trace, path or library name reaches the client | `test_a_bug_outside_the_pipeline_never_leaves_a_job_running` |
| The API, worker and janitor start together on a new database | the loser of the race to create the tables tries again | `test_services_starting_together_create_tables_once` |
| A process dies holding temporary files | the janitor removes work folders older than a day and files nothing points at after the retention period plus a day | `test_sweep_removes_orphans_and_left_work_folders` |

## Server settings

`create_app` refuses to start on any address other than localhost when `A11Y_SIGNING_SECRET` is the development
value or shorter than 32 characters, the reviewer token is shorter than 24, the public address is not HTTPS, or
the open upload routes are on. Containers run as a non-root user with a read-only root, no capabilities,
`no-new-privileges`, memory, CPU and process limits; the worker has no internet access. With picture
descriptions from Claude on, its one way out is the `egress` proxy (`a11y_engine/egress.py`, compose profile
`claude`), which accepts only `CONNECT` to `api.anthropic.com:443` on public addresses; CI checks that it reaches
the Claude API and refuses any other host, and that the worker has no direct way out.

## Dependencies

CI runs `pip-audit` on every locked engine package (the CPU builds of PyTorch are checked by their PyPI version)
and `pnpm audit` on the website. Both were clean on 2026-12-20.

Open since 2026-12-22: Pillow 13.0.0, the newest release, has CVE-2026-137940. A crafted picture can crash
ImageMath, one of its modules. There is no fixed release yet, and older versions have more known problems. Nothing
in the engine or its packages uses ImageMath, so the engine refuses to load it
(`a11y_engine/__init__.py`, `test_pillow_imagemath_cannot_be_loaded`). When a fixed Pillow is out: lock it and
remove the block.

## Not covered here

- Fair turns between clients: one worker takes files in the order they came, so a client's 50-file batch makes
  the next client wait behind it. Fine for a few pilots; per-client turns are the change to make before many.
- The rate limits live in one API process's memory (enough for one server).
- Caddy's access log keeps request addresses with the signed-link query; the links expire within an hour.
- Malware scanning: files are only ever read as PDFs, never run, and are deleted by date; a virus scanner would
  add little for a service that returns the client's own file to the same client.
