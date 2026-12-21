"""A client hears by email when every file of a batch is done."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path

import pytest
from sqlalchemy import update

from a11y_engine.cli import main as cli
from a11y_engine.config import Settings
from a11y_engine.jobs import JobStore, jobs_table
from a11y_engine.notices import notify_once, valid_address


@pytest.fixture
def mail(settings: Settings) -> Settings:
    return settings.model_copy(
        update={
            "smtp_host": "smtp.example.org",
            "smtp_from": "PDF fixes <files@example.org>",
            "site_url": "https://fixes.example.org",
        }
    )


def _batch(store: JobStore, email: str | None, statuses: list[str]) -> tuple[str, list[str]]:
    client = store.create_client("Town clerk", f"hash-{email}-{len(statuses)}", None, None, email)
    batch = store.create_batch(client.id, datetime.now(UTC) + timedelta(days=30))
    ids = []
    for i, status in enumerate(statuses):
        job = store.create(f"uploads/k{i}{batch.id}", client_id=client.id, batch_id=batch.id)
        store.update(job.id, status=status)
        ids.append(job.id)
    return batch.id, ids


class Outbox:
    def __init__(self, fail: bool = False) -> None:
        self.sent: list[EmailMessage] = []
        self.fail = fail

    def __call__(self, settings: Settings, msg: EmailMessage) -> None:
        if self.fail:
            raise OSError("connection refused")
        self.sent.append(msg)


def test_one_message_when_the_last_file_is_done(mail: Settings) -> None:
    store = JobStore(mail.database_url)
    _, ids = _batch(store, "clerk@town.example", ["approved", "awaiting_review", "failed"])
    out = Outbox()
    assert notify_once(mail, store, out) == {"sent": 0, "failed": 0}  # one file still in review
    store.update(ids[1], status="rejected")
    assert notify_once(mail, store, out) == {"sent": 1, "failed": 0}
    assert notify_once(mail, store, out)["sent"] == 0  # once only
    msg = out.sent[0]
    body = msg.get_content()
    assert msg["To"] == "Town clerk <clerk@town.example>"
    assert msg["Subject"] == "1 of 3 files ready"
    assert "1 of the 3 files you sent on" in body
    assert "1 file was held back after a person checked it" in body
    assert "1 file could not be fixed automatically" in body
    assert "https://fixes.example.org/upload" in body
    assert "access=" not in body and "pk_" not in body  # no access code in a message


def test_all_ready_wording(mail: Settings) -> None:
    store = JobStore(mail.database_url)
    _batch(store, "clerk@town.example", ["approved", "approved"])
    out = Outbox()
    notify_once(mail, store, out)
    assert out.sent[0]["Subject"] == "Your files are ready"
    assert "All 2 files you sent on" in out.sent[0].get_content()


def test_a_message_that_fails_is_tried_again(mail: Settings) -> None:
    store = JobStore(mail.database_url)
    _batch(store, "clerk@town.example", ["approved"])
    assert notify_once(mail, store, Outbox(fail=True)) == {"sent": 0, "failed": 1}
    out = Outbox()
    assert notify_once(mail, store, out)["sent"] == 1


def test_no_message_without_an_address_a_server_or_news(mail: Settings, settings: Settings) -> None:
    store = JobStore(mail.database_url)
    _batch(store, None, ["approved"])
    out = Outbox()
    assert notify_once(mail, store, out)["sent"] == 0
    _batch(store, "clerk@town.example", ["approved"])
    assert notify_once(settings, store, out)["sent"] == 0  # no SMTP server set
    # a batch that finished two days ago is marked, not sent
    store2 = JobStore(mail.database_url)
    _, ids = _batch(store2, "old@town.example", ["approved"])
    with store2.engine.begin() as conn:
        conn.execute(
            update(jobs_table)
            .where(jobs_table.c.id == ids[0])
            .values(updated_at=datetime.now(UTC) - timedelta(days=2))
        )
    sent = notify_once(mail, store, out)["sent"]
    assert [m["To"] for m in out.sent] == ["Town clerk <clerk@town.example>"] and sent == 1


@pytest.mark.parametrize(
    ("address", "ok"),
    [
        ("clerk@town.example", True),
        ("a.b+c@sub.town.gov", True),
        ("clerk@town", False),
        ("clerk town@x.org", False),
        ("clerk@x.org\r\nBcc: all@x.org", False),
        ("Clerk <clerk@x.org>", False),
        ("a@b.c,d@e.f", False),
    ],
)
def test_addresses(address: str, ok: bool) -> None:
    assert valid_address(address) is ok


def test_an_older_database_gets_the_new_columns(tmp_path: Path) -> None:
    db = tmp_path / "old.db"
    with sqlite3.connect(db) as conn:
        conn.execute(
            "CREATE TABLE clients (id VARCHAR(36) PRIMARY KEY, name VARCHAR(120) NOT NULL, "
            "token_hash VARCHAR(64) NOT NULL UNIQUE, created_at DATETIME NOT NULL, "
            "expires_at DATETIME, revoked BOOLEAN NOT NULL, files_per_day INTEGER)"
        )
        conn.execute(
            "CREATE TABLE batches (id VARCHAR(36) PRIMARY KEY, client_id VARCHAR(36) NOT NULL, "
            "created_at DATETIME NOT NULL, expires_at DATETIME NOT NULL, deleted_at DATETIME)"
        )
    store = JobStore(f"sqlite:///{db}")
    client = store.create_client("Clerk", "h", None, None, "c@town.example")
    assert store.client(client.id).email == "c@town.example"
    assert store.create_batch(client.id, datetime.now(UTC)).notified_at is None


def test_cli_sets_and_clears_an_address(
    mail: Settings, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("A11Y_DATABASE_URL", mail.database_url)
    monkeypatch.setenv("A11Y_DATA_DIR", str(mail.data_dir))
    from a11y_engine import config

    config.get_settings.cache_clear()
    assert cli(["pilot", "add", "Clerk", "--email", "bad address"]) == 1
    assert cli(["pilot", "add", "Clerk", "--email", "clerk@town.example"]) == 0
    store = JobStore(mail.database_url)
    client = store.clients()[0]
    assert client.email == "clerk@town.example"
    assert cli(["pilot", "email", client.id, "none"]) == 0
    assert store.client(client.id).email is None
    assert cli(["notice-test", "clerk@town.example"]) == 1  # no SMTP server set
    config.get_settings.cache_clear()
    capsys.readouterr()
