from pathlib import Path

import pytest

from a11y_engine.pdf.intake import IntakeError, inspect
from tests.conftest import make_pdf


def code(path: Path, **kw) -> str:
    with pytest.raises(IntakeError) as exc:
        inspect(path, kw.get("max_pages", 500), kw.get("max_bytes", 10_000_000))
    return exc.value.code


def test_good_file(samples: Path) -> None:
    info = inspect(samples / "1-tagged-report.pdf", 500, 10_000_000)
    assert info.pages == 1 and info.tagged and info.has_struct_tree


def test_password(samples: Path) -> None:
    assert code(samples / "6-password-protected.pdf") == "password"


def test_not_pdf(tmp_path: Path) -> None:
    p = tmp_path / "x.pdf"
    p.write_text("hello, I am just text")
    assert code(p) == "not_pdf"


def test_empty(tmp_path: Path) -> None:
    p = tmp_path / "x.pdf"
    p.write_bytes(b"")
    assert code(p) == "empty"


def test_damaged(tmp_path: Path) -> None:
    p = tmp_path / "x.pdf"
    p.write_bytes(b"%PDF-1.7\n garbage garbage")
    assert code(p) == "damaged"


def test_limits(tmp_path: Path) -> None:
    p = make_pdf(tmp_path / "x.pdf", pages=3)
    assert code(p, max_pages=2) == "too_many_pages"
    assert code(p, max_bytes=10) == "too_large"
