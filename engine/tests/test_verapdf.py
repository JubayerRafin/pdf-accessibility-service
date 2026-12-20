import sys
from pathlib import Path

import pytest

from a11y_engine.verapdf import VeraPdfError, parse_report, run_verapdf
from tests.conftest import load_fixture


def test_parse_untagged() -> None:
    rep = parse_report(load_fixture("verapdf_untagged.json"))
    assert not rep.passed_all
    assert rep.failed_rules == 5
    assert {"7.1-8", "7.1-10", "7.1-3", "7.1-11", "6.2-1"} == rep.failed_ids
    assert all(r.description for r in rep.failed)


def test_parse_tagged() -> None:
    rep = parse_report(load_fixture("verapdf_tagged.json"))
    assert rep.passed_all and rep.failed == []


def test_parse_garbage() -> None:
    with pytest.raises(VeraPdfError):
        parse_report({"nope": 1})
    with pytest.raises(VeraPdfError):
        parse_report({"report": {"jobs": [{"taskException": "boom"}]}})


def test_run_missing_binary(tmp_path: Path) -> None:
    with pytest.raises(VeraPdfError, match="not found"):
        run_verapdf(tmp_path / "x.pdf", "/no/such/verapdf")


def test_run_timeout(tmp_path: Path) -> None:
    slow = tmp_path / "slow.py"
    slow.write_text("import time; time.sleep(5)")
    with pytest.raises(VeraPdfError, match="timed out"):
        run_verapdf(tmp_path / "x.pdf", f"{sys.executable} {slow}", timeout_s=1)


def test_run_fake(untagged_pdf: Path, fake_verapdf: str) -> None:
    rep = run_verapdf(untagged_pdf, fake_verapdf)
    assert "7.1-3" in rep.failed_ids


@pytest.mark.verapdf
def test_real_verapdf(samples: Path) -> None:
    import os

    cmd = os.environ.get("A11Y_VERAPDF_CMD")
    if not cmd:
        pytest.skip("A11Y_VERAPDF_CMD not set")
    assert run_verapdf(samples / "1-tagged-report.pdf", cmd).passed_all
    assert "7.1-3" in run_verapdf(samples / "3-untagged-report.pdf", cmd).failed_ids
