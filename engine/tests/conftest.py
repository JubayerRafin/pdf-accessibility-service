from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pikepdf
import pytest

from a11y_engine.config import Settings

SAMPLES = Path(__file__).resolve().parents[2] / "reference" / "pdf-a11y-prototype" / "samples"
FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def samples() -> Path:
    return SAMPLES


@pytest.fixture
def fake_verapdf(tmp_path: Path) -> str:
    """A stand-in CLI: prints the tagged-file report for files whose catalog has /StructTreeRoot,
    otherwise the untagged report minus the rules our settings fixes address."""
    script = tmp_path / "fake_verapdf.py"
    script.write_text(
        f"""
import json, sys
import pikepdf
path = sys.argv[-1]
fx = {str(FIXTURES)!r}
with pikepdf.open(path) as pdf:
    tagged = "/StructTreeRoot" in pdf.Root
    display = bool(pdf.Root.get("/ViewerPreferences", {{}}).get("/DisplayDocTitle", False))
    has_meta = "/Metadata" in pdf.Root
name = "verapdf_tagged.json" if tagged else "verapdf_untagged.json"
data = json.load(open(fx + "/" + name))
vr = data["report"]["jobs"][0]["validationResult"]
vr = vr[0] if isinstance(vr, list) else vr
keep = []
for r in vr["details"]["ruleSummaries"]:
    rid = f"{{r['clause']}}-{{r['testNumber']}}"
    if rid == "7.1-10" and display: continue
    if rid == "7.1-8" and has_meta: continue
    keep.append(r)
vr["details"]["ruleSummaries"] = keep
vr["details"]["failedRules"] = len(keep)
print(json.dumps(data))
"""
    )
    return f"{sys.executable} {script}"


@pytest.fixture
def settings(tmp_path: Path, fake_verapdf: str) -> Settings:
    return Settings(
        data_dir=tmp_path / "var",
        database_url=f"sqlite:///{tmp_path / 'jobs.db'}",
        signing_secret="test-secret-123",
        verapdf_cmd=fake_verapdf,
        public_base_url="http://testserver",
    )


@pytest.fixture
def untagged_pdf(tmp_path: Path, samples: Path) -> Path:
    dst = tmp_path / "untagged.pdf"
    shutil.copyfile(samples / "3-untagged-report.pdf", dst)
    return dst


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


def make_pdf(path: Path, pages: int = 1, title: str | None = None) -> Path:
    pdf = pikepdf.new()
    for _ in range(pages):
        pdf.add_blank_page()
    if title is not None:
        pdf.docinfo["/Title"] = title
    pdf.save(path)
    return path
