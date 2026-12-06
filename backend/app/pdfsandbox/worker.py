"""A child process that reads one untrusted PDF; the parent is `app.parsers.pdf`.

Statements arrive from email and uploads, and PDFium (under casparser) is native code. Reading them in a
separate process means a crash, a hang or a memory bomb costs only this process. It has no database
credentials or encryption key in its environment, a memory and CPU limit, and no way to write files. Only the
PDF bytes and the candidate passwords go in; only plain JSON comes out, and the parent validates it again.

Protocol: stdin is one JSON line `{"op", "passwords", "max_pages", "size"}` followed by `size` bytes of PDF;
stdout is one JSON line. Keep the top-level imports light: this module is also imported by the parent.
"""

import io
import json
import os
import resource
import sys
from collections.abc import Callable
from typing import Any

MEMORY_BYTES = 1 << 30
CPU_SECONDS = 60

type Result = dict[str, Any]

_NOT_A_CAS = "identify the CAS issuer"


def read_cas(pdf: bytes, passwords: list[str], max_pages: int) -> Result:
    import casparser
    from casparser.exceptions import CASParseError, IncorrectPasswordError
    from casparser.types import CASData

    if _page_count(pdf, passwords) > max_pages:
        return {"status": "too_many_pages"}
    for password in ["", *passwords]:  # an unencrypted PDF opens with the empty password
        try:
            data = casparser.read_cas_pdf(io.BytesIO(pdf), password)
        except IncorrectPasswordError:
            continue
        except CASParseError as exc:
            if _NOT_A_CAS in str(exc):
                return {"status": "not_a_cas"}
            raise
        kind = "mf" if isinstance(data, CASData) else "nsdl"
        return {"status": "ok", "password": password, "kind": kind, "data": data.model_dump(mode="json")}
    return {"status": "password_required"}


def layout_pages(pdf: bytes, passwords: list[str], max_pages: int) -> Result:
    import pdfplumber
    from pdfminer.pdfdocument import PDFPasswordIncorrect
    from pdfplumber.utils.exceptions import PdfminerException

    if _page_count(pdf, passwords) > max_pages:
        return {"status": "too_many_pages"}
    for password in ["", *passwords]:
        try:
            with pdfplumber.open(io.BytesIO(pdf), password=password) as doc:
                pages = [page.extract_text(layout=True) or "" for page in doc.pages]
        except PdfminerException as exc:
            # pdfplumber wraps pdfminer's errors; only a wrong password means "try the next one".
            if not isinstance(exc.args[0] if exc.args else None, PDFPasswordIncorrect):
                raise
            continue
        return {"status": "ok", "password": password, "pages": pages}
    return {"status": "password_required"}


def _page_count(pdf: bytes, passwords: list[str]) -> int:
    """Pages of the PDF, read from its page tree before any text is extracted; 0 if no password opens it."""
    import pypdfium2

    for password in ["", *passwords]:
        try:
            document = pypdfium2.PdfDocument(pdf, password=password)
        except pypdfium2.PdfiumError:
            continue
        try:
            return len(document)
        finally:
            document.close()
    return 0


OPERATIONS: dict[str, Callable[[bytes, list[str], int], Result]] = {
    "cas": read_cas,
    "layout": layout_pages,
}


def _limit_resources() -> None:
    for limit, value in (
        (resource.RLIMIT_AS, MEMORY_BYTES),
        (resource.RLIMIT_CPU, CPU_SECONDS),
        (resource.RLIMIT_FSIZE, 0),  # no file can be written
        (resource.RLIMIT_CORE, 0),
    ):
        resource.setrlimit(limit, (value, value))


def main() -> None:
    _limit_resources()
    # Keep the real stdout for the answer; whatever a library prints (even native code) goes to stderr.
    answer = os.fdopen(os.dup(1), "w")
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    header = json.loads(sys.stdin.buffer.readline())
    pdf = sys.stdin.buffer.read(header["size"])
    try:
        result = OPERATIONS[header["op"]](pdf, header["passwords"], header["max_pages"])
    except Exception as exc:
        result = {"status": "error", "type": type(exc).__name__}
    answer.write(json.dumps(result) + "\n")
    answer.flush()


if __name__ == "__main__":
    main()
