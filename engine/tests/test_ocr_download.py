"""The model download gets past a server that is busy for a moment."""

from __future__ import annotations

import hashlib
import io
import urllib.error
from email.message import Message
from pathlib import Path

import pytest

from a11y_engine.ocr import engines

DATA = b"model"


def _serve(monkeypatch: pytest.MonkeyPatch, answers: list[int]) -> list[str]:
    """Answer each request with the next status; 200 gives the file. Returns the requests made."""
    asked: list[str] = []

    def urlopen(url: str, timeout: float) -> io.BytesIO:
        asked.append(url)
        code = answers[min(len(asked), len(answers)) - 1]
        if code != 200:
            raise urllib.error.HTTPError(url, code, "no", Message(), None)
        return io.BytesIO(DATA)

    digest = hashlib.sha256(DATA).hexdigest()
    monkeypatch.setattr(engines, "MODEL_FILES", [("a/model.bin", "https://example.org/m", digest)])
    monkeypatch.setattr(engines.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr("time.sleep", lambda _s: None)
    return asked


def test_a_busy_server_is_asked_again(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    asked = _serve(monkeypatch, [503, 503, 200])
    engines.fetch_models(tmp_path)
    assert (tmp_path / "a/model.bin").read_bytes() == DATA
    assert len(asked) == 3


def test_a_server_that_stays_busy_is_an_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    asked = _serve(monkeypatch, [503])
    with pytest.raises(urllib.error.HTTPError):
        engines.fetch_models(tmp_path)
    assert len(asked) == engines.DOWNLOAD_TRIES


def test_a_missing_file_is_not_asked_for_again(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    asked = _serve(monkeypatch, [404])
    with pytest.raises(urllib.error.HTTPError):
        engines.fetch_models(tmp_path)
    assert len(asked) == 1
