"""Keep signed links out of the logs.

A signed upload or download link works for anyone who has it until it expires, so it must not
sit in a log that a host, a support person or a log service can read. Uvicorn's access log
writes each request's path with its query (`?expires=...&sig=...`); this filter drops the
signature from every log line the engine writes, whichever logger wrote it. Caddy, in front,
drops it from its own access log (deploy/Caddyfile).
"""

from __future__ import annotations

import logging
import re

SECRET_PARAMS = ("sig", "signature", "token", "access", "code")
_QUERY = re.compile(r"([?&](?:" + "|".join(SECRET_PARAMS) + r")=)[^&\s\"']+", re.IGNORECASE)
REDACTED = "REDACTED"


def redact(text: str) -> str:
    """The text with the value of every secret query parameter replaced."""
    return _QUERY.sub(lambda m: m.group(1) + REDACTED, text)


class RedactSecrets(logging.Filter):
    """Rewrite a record's message and arguments so no signed link reaches a handler."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(redact(a) if isinstance(a, str) else a for a in record.args)
        elif isinstance(record.args, dict):
            record.args = {
                k: redact(v) if isinstance(v, str) else v for k, v in record.args.items()
            }
        return True


_FILTER = RedactSecrets()


def install() -> None:
    """Add the filter to the loggers that see request paths, and to the root's handlers.

    Safe to call more than once; uvicorn sets up its loggers before it builds the app, so
    calling this from `create_app` covers them.
    """
    for name in ("uvicorn.access", "uvicorn.error", "uvicorn", "a11y_engine", ""):
        logger = logging.getLogger(name)
        if _FILTER not in logger.filters:
            logger.addFilter(_FILTER)
        for handler in logger.handlers:
            if _FILTER not in handler.filters:
                handler.addFilter(_FILTER)
