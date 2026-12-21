"""Signed links never reach a log line."""

from __future__ import annotations

import logging

import pytest

from a11y_engine import logs
from a11y_engine.api import create_app

LINK = "/v1/files/outputs/ab12.pdf?expires=1766300000&sig=0f3a9c" + "e" * 58


def test_redact_drops_signatures_and_keeps_the_rest() -> None:
    out = logs.redact(f'127.0.0.1:5000 - "GET {LINK} HTTP/1.1" 200')
    assert "0f3a9c" not in out
    assert "/v1/files/outputs/ab12.pdf?expires=1766300000&sig=REDACTED" in out
    assert logs.redact("/v1/review/queue?page=2") == "/v1/review/queue?page=2"
    assert logs.redact("x?token=abc&Signature=def") == "x?token=REDACTED&Signature=REDACTED"


def test_uvicorn_access_lines_are_redacted(settings, caplog: pytest.LogCaptureFixture) -> None:
    create_app(settings)
    access = logging.getLogger("uvicorn.access")
    handler = caplog.handler
    access.addHandler(handler)
    try:
        with caplog.at_level(logging.INFO, logger="uvicorn.access"):
            # uvicorn's own format: client, method, path with query, version, status
            access.info('%s - "%s %s HTTP/%s" %d', "1.2.3.4:5", "GET", LINK, "1.1", 200)
            logging.getLogger("a11y_engine.worker").warning("fetched %s", LINK)
    finally:
        access.removeHandler(handler)
    lines = [r.getMessage() for r in caplog.records]
    assert len(lines) >= 2 and "0f3a9c" not in caplog.text
    assert all("sig=REDACTED" in line for line in lines)


def test_install_is_idempotent() -> None:
    logs.install()
    logs.install()
    assert logging.getLogger("uvicorn.access").filters.count(logs._FILTER) == 1
