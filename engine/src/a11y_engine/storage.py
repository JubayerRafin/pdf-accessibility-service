"""Object storage with signed, expiring URLs.

LocalStorage keeps objects on disk and signs URLs with HMAC-SHA256, so the API never
streams files through business logic. A Supabase Storage backend can implement the same
interface later (see docs/decisions/0004-storage-and-jobs.md).
"""

from __future__ import annotations

import hashlib
import hmac
import re
import shutil
import time
from pathlib import Path
from typing import Protocol
from urllib.parse import urlencode

_KEY = re.compile(r"^[a-z]+/[A-Za-z0-9_-]{8,64}(\.[a-z]{2,4})?$")


class StorageError(Exception):
    pass


class Storage(Protocol):
    def signed_url(self, key: str, method: str, ttl_s: int) -> tuple[str, int]: ...
    def verify(self, key: str, method: str, expires: int, sig: str) -> bool: ...
    def path(self, key: str) -> Path: ...
    def exists(self, key: str) -> bool: ...
    def put_file(self, key: str, src: Path) -> None: ...
    def delete(self, key: str) -> None: ...


class LocalStorage:
    def __init__(self, root: Path, secret: str, base_url: str) -> None:
        self.root = root / "objects"
        self.root.mkdir(parents=True, exist_ok=True)
        self._secret = secret.encode()
        self.base_url = base_url.rstrip("/")

    @staticmethod
    def check_key(key: str) -> str:
        if not _KEY.match(key):
            raise StorageError("invalid key")
        return key

    def _sign(self, key: str, method: str, expires: int) -> str:
        msg = f"{method.upper()}\n{key}\n{expires}".encode()
        return hmac.new(self._secret, msg, hashlib.sha256).hexdigest()

    def signed_url(self, key: str, method: str, ttl_s: int) -> tuple[str, int]:
        self.check_key(key)
        expires = int(time.time()) + ttl_s
        query = urlencode({"expires": expires, "sig": self._sign(key, method, expires)})
        route = "uploads" if method.upper() == "PUT" else "files"
        return f"{self.base_url}/v1/{route}/{key}?{query}", expires

    def verify(self, key: str, method: str, expires: int, sig: str) -> bool:
        try:
            self.check_key(key)
        except StorageError:
            return False
        if expires < time.time():
            return False
        return hmac.compare_digest(self._sign(key, method, expires), sig)

    def path(self, key: str) -> Path:
        return self.root / self.check_key(key)

    def exists(self, key: str) -> bool:
        return self.path(key).is_file()

    def put_file(self, key: str, src: Path) -> None:
        dst = self.path(key)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)

    def delete(self, key: str) -> None:
        self.path(key).unlink(missing_ok=True)
