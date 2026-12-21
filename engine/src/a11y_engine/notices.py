"""Tell a client by email when every file of a batch is done.

The purge loop calls `notify_once` about once a minute. A batch is done when every file in it
is approved, not released, failed or deleted; its client gets one message, if the client has
an email address and the server has an SMTP server set (`A11Y_SMTP_*`). The message says how
many files are ready and how many wait for a person, and points to the upload page. It holds
no access code and no download link: the client opens the page with the link they already
have. A message that can't be sent is tried again on the next pass.
"""

from __future__ import annotations

import re
import smtplib
import ssl
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from email.utils import formataddr, make_msgid, parseaddr

from a11y_engine.config import Settings
from a11y_engine.jobs import Batch, Client, Job, JobStore

FINAL = {"approved", "rejected", "failed", "expired"}
# A batch that finished longer ago than this is marked without a message: turning messages on,
# or giving a client an address, must not send a pile of old news.
STALE = timedelta(days=1)
_ADDRESS = re.compile(r"^[^@\s<>,;\"]+@[^@\s<>,;\"]+\.[^@\s<>,;\"]+$")


def valid_address(address: str) -> bool:
    return len(address) <= 254 and bool(_ADDRESS.match(address))


Send = Callable[[Settings, EmailMessage], None]


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def compose(settings: Settings, client: Client, batch: Batch, jobs: list[Job]) -> EmailMessage:
    ready = sum(1 for j in jobs if j.status == "approved")
    held = sum(1 for j in jobs if j.status == "rejected")
    failed = sum(1 for j in jobs if j.status == "failed")
    sent = batch.created_at.strftime("%B %-d, %Y")
    lines = [f"Hello {client.name},", ""]
    if ready == len(jobs):
        lines.append(
            f"All {_count(ready, 'file', 'files')} you sent on {sent} are ready to download."
        )
    else:
        lines.append(
            f"{ready} of the {_count(len(jobs), 'file', 'files')} you sent on {sent} "
            f"{'is' if ready == 1 else 'are'} ready to download."
        )
    if held:
        lines.append(
            f"{_count(held, 'file was', 'files were')} held back after a person checked "
            f"{'it' if held == 1 else 'them'}: we will contact you about "
            f"{'it' if held == 1 else 'them'}."
        )
    if failed:
        lines.append(
            f"{_count(failed, 'file', 'files')} could not be fixed automatically: we will look at "
            f"{'it' if failed == 1 else 'them'} and contact you."
        )
    lines += [
        "",
        "To download, open the upload page with the access link we gave you:",
        f"{settings.site_url.rstrip('/')}/upload",
        "",
        f"The files are deleted on {batch.expires_at.strftime('%B %-d, %Y')}.",
        "",
        "This message was sent automatically when the last file of your batch was done.",
    ]
    msg = EmailMessage()
    msg["From"] = settings.smtp_from
    msg["To"] = formataddr((client.name, client.email or ""))
    if settings.smtp_reply_to:
        msg["Reply-To"] = settings.smtp_reply_to
    subject = (
        "Your files are ready" if ready == len(jobs) else f"{ready} of {len(jobs)} files ready"
    )
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid(
        domain=parseaddr(settings.smtp_from)[1].partition("@")[2] or None
    )
    msg.set_content("\n".join(lines) + "\n")
    return msg


def test_message(settings: Settings, address: str) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = settings.smtp_from
    msg["To"] = address
    msg["Subject"] = "Test message from the PDF service"
    msg.set_content(
        "This is a test. If you can read it, clients will get a message when their files are "
        "ready.\n"
    )
    return msg


def smtp_send(settings: Settings, msg: EmailMessage) -> None:
    context = ssl.create_default_context()
    if settings.smtp_security == "ssl":
        server: smtplib.SMTP = smtplib.SMTP_SSL(
            settings.smtp_host, settings.smtp_port, timeout=20, context=context
        )
    else:
        server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20)
    with server:
        if settings.smtp_security == "starttls":
            server.starttls(context=context)
        if settings.smtp_user:
            server.login(settings.smtp_user, settings.smtp_password)
        server.send_message(msg)


def notify_once(settings: Settings, store: JobStore, send: Send = smtp_send) -> dict[str, int]:
    """Send the message for every batch that has just finished. Returns counts."""
    out = {"sent": 0, "failed": 0}
    if not settings.notices_on:
        return out
    for batch in store.batches_to_notify():
        jobs = store.in_batch(batch.id)
        if not jobs or any(j.status not in FINAL for j in jobs):
            continue
        if all(j.status == "expired" for j in jobs):
            continue  # nothing left to say
        client = store.client(batch.client_id)
        if client is None or not client.email or client.revoked:
            continue
        if not valid_address(client.email):
            continue
        if not store.claim_notice(batch.id):
            continue  # another process sends it
        last = max(j.updated_at for j in jobs)
        if last.tzinfo is None:
            last = last.replace(tzinfo=UTC)
        if datetime.now(UTC) - last > STALE:
            continue  # old news: marked, not sent
        try:
            send(settings, compose(settings, client, batch, jobs))
            out["sent"] += 1
        except (OSError, smtplib.SMTPException) as exc:
            store.release_notice(batch.id)
            out["failed"] += 1
            print(f"notice for batch {batch.id} not sent ({type(exc).__name__})", flush=True)
    return out
