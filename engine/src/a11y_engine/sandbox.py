"""Run work on an untrusted PDF in a child process with hard limits.

A PDF can be built to make any reader spin or grow without end: a 2 MB file whose page inflates to
2 GB, an image of 60 000 by 60 000 pixels, a loop in the page tree. The readers the engine uses
(qpdf through pikepdf, PDFium, pdfminer, Docling, veraPDF) are written in C, C++, Python and Java,
and none of them can be told "stop at 1.5 GB" from the outside. So every step that reads a client's
file runs in a child process that this module watches:

- **Wall time.** Past the limit the child and everything it started (veraPDF's Java) are killed.
- **Memory.** The resident memory of the child and its children is read from /proc several times a
  second; past the limit they are all killed. This counts what the process really uses, so the
  Java and PyTorch address-space reservations (several GB that are never touched) don't trip it.
- **Process limits.** No core dumps, a cap on the size of any file it writes, a cap on open files
  (set by the child itself before it reads anything).
- **Its own session.** Killing the session kills veraPDF and anything else it started.

The child gets a JSON request naming one of a few allowed functions; nothing from the file decides
what runs. The parent gets back the function's JSON result, or a failure code that is safe to show:
`timeout`, `memory` or `crashed`. The child's stderr is kept for the operator's log only.
"""

from __future__ import annotations

import contextlib
import importlib
import json
import logging
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

log = logging.getLogger("a11y_engine.sandbox")

# The only functions a child may run ("module:function"); each takes and returns JSON values.
ALLOWED = {
    "a11y_engine.worker:run_job_in_child",
    "a11y_engine.review:rewrite_in_child",
    "a11y_engine.review:block_lines_in_child",
    "a11y_engine.review:rewrite_repair_in_child",
    "a11y_engine.review:rewrite_forms_in_child",
    "a11y_engine.word.edit:edit_word_in_child",
    "a11y_engine.structure.verify:render_png_in_child",
    "a11y_engine.pictures:fingerprints_in_child",
    "a11y_engine.pictures:crop_in_child",
    "a11y_engine.inventory:check_file",
    "a11y_engine.structure.readaloud:read_aloud_in_child",
    "a11y_engine.pipeline.stages:analyse_in_child",
    "a11y_engine.sandbox:_selftest",
}

_PAGE = os.sysconf("SC_PAGE_SIZE") if hasattr(os, "sysconf") else 4096
# Set in the child: its memory limit, so heavy steps can choose a lighter road before reaching it
BUDGET_ENV = "A11Y_SANDBOX_MEMORY_MB"


@dataclass(frozen=True)
class Limits:
    wall_s: float
    memory_mb: int
    file_mb: int = 2048  # largest file the child may write
    open_files: int = 4096
    poll_s: float = 0.1


@dataclass
class Outcome:
    ok: bool
    value: Any = None
    code: str | None = None  # "timeout", "memory" or "crashed" when not ok
    seconds: float = 0.0
    peak_mb: int = 0

    @property
    def failure_words(self) -> str:
        return FAILURE_WORDS.get(self.code or "", FAILURE_WORDS["crashed"])


# Plain words for each way a child can be stopped. Shown to reviewers and, through the client
# status, to clients; they name no library, path or address.
FAILURE_WORDS = {
    "timeout": "The file took longer than the time limit to fix automatically.",
    "memory": "The file needs more memory than the limit to fix automatically.",
    "crashed": "The file could not be read safely.",
}


def _tree_rss_mb(root_pid: int) -> int:
    """Resident memory, in MB, of every process in the child's session (Linux /proc)."""
    total = 0
    try:
        pids = [int(p) for p in os.listdir("/proc") if p.isdigit()]
    except OSError:
        return 0
    for pid in pids:
        try:
            with open(f"/proc/{pid}/stat", "rb") as fh:
                fields = fh.read().rsplit(b")", 1)[1].split()
            # fields[3] is the session id once the "pid (comm)" prefix is cut (field 6 of stat)
            if int(fields[3]) != root_pid:
                continue
            with open(f"/proc/{pid}/statm", "rb") as fh:
                total += int(fh.read().split()[1]) * _PAGE
        except (OSError, ValueError, IndexError):
            continue
    return total // (1024 * 1024)


def trim_memory() -> None:
    """Collect garbage and hand freed heap back to the system (glibc keeps it otherwise), so the
    next heavy step starts from what is really in use. Linux only; a no-op elsewhere."""
    import ctypes
    import gc

    gc.collect()
    with contextlib.suppress(OSError, AttributeError):
        ctypes.CDLL("libc.so.6").malloc_trim(0)


def memory_room_mb() -> float | None:
    """Inside a sandbox child: MB left before the limit (the child and what it started count).
    None outside a sandbox."""
    budget = os.environ.get(BUDGET_ENV)
    if not budget:
        return None
    try:
        return float(budget) - _tree_rss_mb(os.getsid(0))
    except (ValueError, OSError):
        return None


def _kill_session(proc: subprocess.Popen[bytes]) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)
    with contextlib.suppress(ProcessLookupError):
        proc.kill()


def _set_own_limits(file_mb: int, open_files: int) -> None:
    """Set in the child itself, first thing, so the parent needs no pre-exec hook (unsafe when
    the parent has threads, as the API does)."""
    import resource

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    fsize = file_mb * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_FSIZE, (fsize, fsize))
    _, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    want = open_files if hard == resource.RLIM_INFINITY else min(open_files, hard)
    resource.setrlimit(resource.RLIMIT_NOFILE, (want, want))


def run(
    target: str,
    args: dict[str, Any],
    limits: Limits,
    work_dir: Path,
    own_session: bool = True,
) -> Outcome:
    """Run `target(**args)` in a limited child process; `args` and the result are JSON.

    `own_session=False` is for a step inside a sandbox child that should give its memory back when
    it ends: it stays in the parent's session, so the parent's watcher counts it and stops it with
    everything else, and only the wall time is watched here."""
    if target not in ALLOWED:
        raise ValueError(f"not an allowed sandbox target: {target}")
    work_dir.mkdir(parents=True, exist_ok=True)
    request = work_dir / "sandbox-request.json"
    result = work_dir / "sandbox-result.json"
    result.unlink(missing_ok=True)
    request.write_text(
        json.dumps(
            {
                "target": target,
                "args": args,
                "result": str(result),
                "file_mb": limits.file_mb,
                "open_files": limits.open_files,
                "memory_mb": limits.memory_mb,
            }
        )
    )
    t0 = time.monotonic()
    peak = 0
    # stderr goes to a file, not a pipe: a chatty child would fill a pipe and stall
    err_path = work_dir / "sandbox-stderr.txt"
    with err_path.open("wb") as err:
        proc = subprocess.Popen(
            [sys.executable, "-m", "a11y_engine.sandbox", str(request)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=err,
            start_new_session=own_session,
            close_fds=True,
        )
    code: str | None = None
    try:
        while True:
            try:
                proc.wait(timeout=limits.poll_s)
                break
            except subprocess.TimeoutExpired:
                pass
            rss = _tree_rss_mb(proc.pid) if own_session else 0
            peak = max(peak, rss)
            if rss > limits.memory_mb:
                code = "memory"
            elif time.monotonic() - t0 > limits.wall_s:
                code = "timeout"
            if code:
                _kill_session(proc)
                proc.wait()
                break
    finally:
        if own_session:
            _kill_session(proc)  # anything the child left running in its session
        else:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
    stderr = _tail(err_path)
    err_path.unlink(missing_ok=True)
    request.unlink(missing_ok=True)
    seconds = round(time.monotonic() - t0, 3)
    if code is None and proc.returncode == 0 and result.is_file():
        value = json.loads(result.read_text())
        result.unlink(missing_ok=True)
        return Outcome(True, value, None, seconds, peak)
    if code is None:
        # MemoryError inside the child, or a native crash: both count as "can't read safely",
        # except a MemoryError, which is the memory limit by another road.
        code = "memory" if "MemoryError" in stderr else "crashed"
    log.warning(
        "sandbox %s stopped: %s after %.1fs, peak %d MB, exit %s; %s",
        target,
        code,
        seconds,
        peak,
        proc.returncode,
        stderr.strip().splitlines()[-1:] if stderr.strip() else "",
    )
    return Outcome(False, None, code, seconds, peak)


def _tail(path: Path, size: int = 4000) -> str:
    try:
        with path.open("rb") as fh:
            fh.seek(max(0, path.stat().st_size - size))
            return fh.read().decode("utf-8", "replace")
    except OSError:
        return ""


def _selftest(
    mode: str, mb: int = 0, seconds: float = 0.0, seconds_or_path: str = ""
) -> dict[str, Any]:
    """For the tests: behave well, hog memory, sleep, crash, or start a grandchild that hogs."""
    if mode == "ok":
        return {"echo": mb}
    if mode == "room":
        return {"room": memory_room_mb()}
    if mode == "memory":
        hog = []
        for _ in range(mb):
            hog.append(bytearray(1024 * 1024))
            time.sleep(0.001)
        return {"held": len(hog)}
    if mode == "sleep":
        time.sleep(seconds)
        return {"slept": seconds}
    if mode == "crash":
        os.kill(os.getpid(), signal.SIGSEGV)
    if mode == "grandchild-sleep":
        subprocess.Popen([sys.executable, "-c", f"import time; time.sleep({seconds})"])
        time.sleep(seconds)
        return {}
    if mode == "big-file":
        with open(str(seconds_or_path), "wb") as fh:
            for _ in range(mb):
                fh.write(b"\0" * 1024 * 1024)
        return {}
    raise ValueError(mode)


def _main(request_path: str) -> int:
    request = json.loads(Path(request_path).read_text())
    _set_own_limits(int(request["file_mb"]), int(request["open_files"]))
    os.environ[BUDGET_ENV] = str(request["memory_mb"])
    target = request["target"]
    if target not in ALLOWED:
        return 2
    module, _, name = target.partition(":")
    fn = getattr(importlib.import_module(module), name)
    value = fn(**request["args"])
    out = Path(request["result"])
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, default=str))
    tmp.replace(out)
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1]))
