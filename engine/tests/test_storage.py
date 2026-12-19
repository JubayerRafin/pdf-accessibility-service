import time
from pathlib import Path

import pytest

from a11y_engine.storage import LocalStorage, StorageError


def store(tmp_path: Path) -> LocalStorage:
    return LocalStorage(tmp_path, "secret-123", "http://x")


def test_signed_url_roundtrip(tmp_path: Path) -> None:
    s = store(tmp_path)
    url, exp = s.signed_url("uploads/abcdefgh123.pdf", "PUT", 60)
    sig = url.split("sig=")[1]
    assert s.verify("uploads/abcdefgh123.pdf", "PUT", exp, sig)
    assert not s.verify("uploads/abcdefgh123.pdf", "GET", exp, sig)  # method is signed
    assert not s.verify("uploads/abcdefgh999.pdf", "PUT", exp, sig)  # key is signed
    assert not s.verify("uploads/abcdefgh123.pdf", "PUT", exp + 1, sig)  # expiry is signed


def test_expired(tmp_path: Path) -> None:
    s = store(tmp_path)
    exp = int(time.time()) - 1
    assert not s.verify(
        "uploads/abcdefgh123.pdf", "PUT", exp, s._sign("uploads/abcdefgh123.pdf", "PUT", exp)
    )


@pytest.mark.parametrize(
    "key", ["../etc/passwd", "uploads/../../x", "uploads/a b", "/abs/path12345", "uploads/short"]
)
def test_bad_keys(tmp_path: Path, key: str) -> None:
    with pytest.raises(StorageError):
        store(tmp_path).path(key)
