"""Read PDFs in a separate, limited process (`app.pdfsandbox.worker`) and hand back plain results."""

import json
import logging
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from casparser.types import CASData, NSDLCASData
from pydantic import ValidationError

from app.parsers.base import PasswordRequiredError

log = logging.getLogger(__name__)

MAX_PAGES = 200
TIMEOUT_SECONDS = 60

_APP_ROOT = Path(__file__).resolve().parents[2]
_COMMAND = [sys.executable, "-m", "app.pdfsandbox.worker"]


class PdfReadError(Exception):
    """The PDF could not be read; the subclass says why (it is what the email is recorded with)."""


class PdfTooManyPages(PdfReadError):
    pass


class PdfTimeout(PdfReadError):
    pass


class PdfWorkerFailed(PdfReadError):
    """The child crashed, ran out of memory or sent something unreadable."""


@dataclass(frozen=True, slots=True)
class LayoutPages:
    pages: list[str]
    password: str  # the one that opened the PDF


def read_cas(pdf: bytes, passwords: list[str]) -> tuple[CASData | NSDLCASData, str] | None:
    """(parsed CAS, password used), or None if the PDF is not a CAS. Raises PasswordRequiredError if no
    password opens it."""
    answer = _run("cas", pdf, passwords)
    if answer["status"] == "not_a_cas":
        return None
    try:
        model = CASData if answer["kind"] == "mf" else NSDLCASData
        return model.model_validate(answer["data"]), str(answer["password"])
    except (KeyError, ValidationError) as exc:
        raise PdfWorkerFailed("unreadable answer") from exc


def layout_pages(pdf: bytes, passwords: list[str]) -> LayoutPages:
    """The text of every page, laid out as printed. Raises PasswordRequiredError if no password opens it."""
    answer = _run("layout", pdf, passwords)
    pages, password = answer.get("pages"), answer.get("password")
    if not (isinstance(pages, list) and all(isinstance(p, str) for p in pages) and isinstance(password, str)):
        raise PdfWorkerFailed("unreadable answer")
    return LayoutPages(pages, password)


def _run(op: str, pdf: bytes, passwords: list[str]) -> dict[str, Any]:
    header = {"op": op, "passwords": passwords, "max_pages": MAX_PAGES, "size": len(pdf)}
    try:
        done = subprocess.run(  # noqa: S603 - our own module, fixed arguments
            _COMMAND,
            input=json.dumps(header).encode() + b"\n" + pdf,
            capture_output=True,
            timeout=TIMEOUT_SECONDS,
            cwd=_APP_ROOT,
            # Nothing from our environment: the child must not see the database URL or the encryption key.
            env={"PYTHONDONTWRITEBYTECODE": "1"},
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise PdfTimeout(f"no answer in {TIMEOUT_SECONDS} s") from exc
    try:
        answer = json.loads(done.stdout)
        status = answer["status"]
    except (ValueError, KeyError, TypeError) as exc:
        # Say how it ended (an exit code or a signal), never what the document held.
        raise PdfWorkerFailed(f"PDF reader exited with code {done.returncode}") from exc
    match status:
        case "ok" | "not_a_cas":
            return dict(answer)
        case "password_required":
            raise PasswordRequiredError
        case "too_many_pages":
            raise PdfTooManyPages(f"more than {MAX_PAGES} pages")
        case _:
            log.warning("PDF reader failed with %s", answer.get("type"))
            raise PdfWorkerFailed(str(answer.get("type")))
