"""Logging set-up that keeps personal data out of logs: no values in database errors, no query strings."""

import logging
from typing import Any

from sqlalchemy.exc import DBAPIError

DATABASE_ERROR = "<database error; details hidden>"


class HideDatabaseErrorDetails(logging.Filter):
    """Database error messages can quote the failing row ("Key (...)=(...) already exists"), which here is
    amounts, descriptions and account numbers. Keep the traceback and the exception type; drop the message."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.exc_info and record.exc_info[1] is not None and not record.exc_text:
            text = logging.Formatter().formatException(record.exc_info)
            for message in _database_messages(record.exc_info[1]):
                text = text.replace(message, DATABASE_ERROR)
            record.exc_text = text  # the formatter reuses it
        return True


def _database_messages(exc: BaseException | None) -> set[str]:
    messages: set[str] = set()
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if isinstance(exc, DBAPIError):
            messages |= {str(exc), str(exc.orig)}
        exc = exc.__cause__ or exc.__context__
    return {m for m in messages if m}


class HideQueryString(logging.Filter):
    """uvicorn's access log prints the request line, e.g. `/api/gmail/callback?code=...`."""

    def filter(self, record: logging.LogRecord) -> bool:
        args: Any = record.args
        if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str):
            record.args = (*args[:2], args[2].partition("?")[0], *args[3:])
        return True


def configure_logging(level: str) -> None:
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    hide_details = HideDatabaseErrorDetails()
    for handler in (*logging.getLogger().handlers, *logging.getLogger("uvicorn").handlers):
        handler.addFilter(hide_details)
    logging.getLogger("uvicorn.access").addFilter(HideQueryString())
