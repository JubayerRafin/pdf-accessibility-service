"""Who may send files: pilot clients with an access link.

An access link carries a random token (`pk_...`). Only its SHA-256 hash is stored, so a copy of
the database can't be used to sign in. `ClientAuth` is the seam for another sign-in method: a
Supabase Auth backend can verify the user's JWT and map it to a client the same way.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime
from typing import Protocol

from a11y_engine.jobs import Client, JobStore

TOKEN_PREFIX = "pk_"  # noqa: S105 (a prefix, not a secret)


def new_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(24)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class ClientAuth(Protocol):
    def authenticate(self, credential: str) -> Client | None: ...


class TokenAuth:
    """Access-link tokens checked against the hashes in the clients table."""

    def __init__(self, store: JobStore) -> None:
        self.store = store

    def authenticate(self, credential: str) -> Client | None:
        if not credential.startswith(TOKEN_PREFIX) or not 20 <= len(credential) <= 100:
            return None
        client = self.store.client_by_hash(hash_token(credential))
        if client is None or client.revoked:
            return None
        if client.expires_at is not None and client.expires_at < datetime.now(UTC):
            return None
        return client
