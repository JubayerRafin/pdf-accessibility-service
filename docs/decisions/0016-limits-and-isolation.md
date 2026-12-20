# 16. Limits and isolation for clients' files: a limited child per file, cheap checks at intake, recovery by the janitor

Date: 2026-12-20 · Status: accepted

**Context.** Pilot clients will send real files. A PDF can be built to make a reader spin or grow without end,
and some arrive broken. Before this change a 2 MB file that inflates to 2 GB ran past 400 seconds and 4 GB: on
the one-server stack the container's memory limit would kill the whole worker, RQ would mark the job failed, and
the database would show the file "being fixed" forever. Nothing put stuck or lost jobs back in line, an upload
link could bring a file back after it was registered, and the server would start with the development secret.
The same bomb froze the browser checker at over 6 GB. The readers (qpdf, PDFium, pdfminer, Docling, veraPDF)
are C, C++, Python and Java; none takes a memory limit from the caller.

**Options.**

| Option | Stops a bomb in C or Java | Keeps the worker alive | Cost |
|---|---|---|---|
| Rely on the container's memory limit and RQ's timeout | yes, by killing the container | no: the job is left "running" | none |
| `RLIMIT_AS` on the job | yes | yes | trips on address space PyTorch and the JVM reserve but never touch (several GB), so normal files fail |
| Python `signal.alarm` and try/except | no: neither reaches code running in C | partly | none |
| **A child process per file, watched from outside (time, resident memory from `/proc`), in its own session** | **yes** | **yes** | one Python start per file (under 1 s; RQ already forks one per job) |
| A container per file | yes | yes | needs the Docker socket in the worker, which would be worse than the risk |

**Decision.**

- **One limited child per file** ([`sandbox.py`](../../engine/src/a11y_engine/sandbox.py)): the worker's job (900 s,
  3,200 MB), a reviewer's edit (300 s, 1,200 MB) and each review page picture (30 s, 600 MB). Resident memory of
  the child's whole session is read several times a second, so the Java and PyTorch reservations don't count
  and veraPDF's memory does. The child also gets no core dumps, a cap on written file size and open files. It
  may run only functions named in an allow-list; nothing from the file decides what runs. A stopped child is a
  failure with plain words ("took too long", "too complex", "could not be read safely").
- **Cheap checks at intake** ([`pdf/safety.py`](../../engine/src/a11y_engine/pdf/safety.py)) and the same in the
  checker ([`safety.ts`](../../apps/web/src/lib/checker/safety.ts)): page size (200 inches, the format's own
  limit), decoded drawing instructions per page and in total (counted while inflating, never held), decoded size
  of each picture, number of objects, a page tree with no pages. They make the common bombs fail in a second
  with a reason; the child's limits catch the rest.
- **Damaged files that qpdf can rebuild are repaired first**, and the proof that no page changed compares against
  the repaired copy; the report says so.
- **Active content is named, not removed**: scripts, launch and submit actions, attached files, rich media and XFA
  are the author's. The engine runs none of it, the reviewer is warned before opening the file, and the client's
  report says it is there.
- **Every file ends where people can see it.** The worker claims a file once (a conditional update), counts its
  attempts, and turns any error into a failed file with plain words. The janitor checks every minute: a file
  running longer than a job may take, with no live RQ job, goes back in line once and fails the second time;
  a file queued in the database but unknown to Redis goes back in line. RQ jobs carry the engine job's id so
  this can be checked.
- **Upload links work once** (the plain route gets slots too), registration can be retried before the upload ends,
  each request writes its own part file.
- **Unsafe settings stop the server**: the development secret, a short reviewer token, an HTTP public address or
  the open upload routes, anywhere but localhost.
- **Cleanup**: work folders a killed process left behind (after a day) and files nothing points at (after the
  retention period plus a day).

**Measured** on 2026-12-20 on a 4-core, 15 GB CPU-only machine: 16 hostile files before and after (table in
[docs/security.md](../security.md)); 868 benchmark files through the new intake checks: none refused, 20 with
active content named, 2 repaired, slowest check 0.02 s; checker agreement with veraPDF unchanged at 97.3% and its
speed unchanged; the load test and the crash tests are in the README.

**Long files.** The first load test showed that the limits alone would have turned long reports into failures:
a 50-page file needed 4.0 GB (enough, before this change, to kill the 4 GB worker). Four fixes, each measured:
Docling's runs are unloaded and the heap trimmed after each (2.5 GB held after 50 pages became a flat 1.5 GB);
2 pages a run instead of 8 (peak 1.7 GB instead of 2.5 GB, same speed); the layout step reads pages without
keeping pikepdf's operator lists, which only the repair of tagged files uses (542 to 217 MB on 50 pages); and the
layout step runs in its own process inside the job's child, so the 2.3 GB it held on 200 pages goes back before
veraPDF's Java starts. When the sandbox's room still runs low, the light table reader takes the rest of the file,
as it already did when Docling's time ran out. Result: 50 pages in 138 s at 2.1 GB, 200 pages in 324 s at
2.4 GB, 400 pages in 480 s at 3.1 GB.

**Consequences.** One more process start per file. A file past a limit is refused even if a bigger machine could
fix it; the limits are settings (`A11Y_JOB_TIMEOUT_S`, `A11Y_JOB_MEMORY_MB`, `A11Y_MAX_*`). The checks at intake
only measure Flate and unfiltered streams; other filters rely on the child's limits. Files still go through one
worker in order of arrival.
