"""Wrapper around the veraPDF command line (PDF/UA-1 profile).

veraPDF decides machine-checkable PDF/UA rules. Neither this code nor Claude decides
that a file "passes"; we only report what veraPDF found.
"""

from __future__ import annotations

import json
import shlex
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


class VeraPdfError(RuntimeError):
    pass


@dataclass(frozen=True)
class RuleResult:
    clause: str
    test: int
    failed_checks: int
    description: str

    @property
    def rule_id(self) -> str:
        return f"{self.clause}-{self.test}"


@dataclass
class VeraReport:
    profile: str
    passed_all: bool
    passed_rules: int
    failed_rules: int
    failed: list[RuleResult] = field(default_factory=list)

    @property
    def failed_ids(self) -> set[str]:
        return {r.rule_id for r in self.failed}

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["failed"] = [{**asdict(r), "rule_id": r.rule_id} for r in self.failed]
        return d


def parse_report(raw: dict[str, Any]) -> VeraReport:
    """Parse the JSON printed by `verapdf --format json` (one file per call)."""
    try:
        job = raw["report"]["jobs"][0]
    except (KeyError, IndexError, TypeError) as exc:
        raise VeraPdfError("unexpected veraPDF output") from exc
    if job.get("taskException") or "validationResult" not in job:
        raise VeraPdfError("veraPDF could not validate the file")
    vr = job["validationResult"]
    if isinstance(vr, list):
        vr = vr[0]
    details = vr.get("details", {})
    failed = [
        RuleResult(
            clause=str(r.get("clause")),
            test=int(r.get("testNumber", 0)),
            failed_checks=int(r.get("failedChecks", 0)),
            description=str(r.get("description", ""))[:500],
        )
        for r in details.get("ruleSummaries", [])
        if r.get("status", "failed") == "failed"
    ]
    return VeraReport(
        profile=str(vr.get("profileName", "PDF/UA-1")),
        passed_all=bool(vr.get("compliant", False)),
        passed_rules=int(details.get("passedRules", 0)),
        failed_rules=int(details.get("failedRules", len(failed))),
        failed=failed,
    )


def run_verapdf(path: Path, cmd: str, timeout_s: int = 180, flavour: str = "ua1") -> VeraReport:
    args = [*shlex.split(cmd), "-f", flavour, "--format", "json", str(path)]
    try:
        proc = subprocess.run(args, capture_output=True, timeout=timeout_s, check=False)
    except FileNotFoundError as exc:
        raise VeraPdfError(f"veraPDF not found: {args[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise VeraPdfError("veraPDF timed out") from exc
    out = proc.stdout.decode("utf-8", "replace")
    start = out.find("{")
    if start < 0:
        raise VeraPdfError("veraPDF printed no JSON")
    try:
        raw = json.loads(out[start:])
    except json.JSONDecodeError as exc:
        raise VeraPdfError("veraPDF printed invalid JSON") from exc
    return parse_report(raw)
