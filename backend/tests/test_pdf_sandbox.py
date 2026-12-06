"""Untrusted PDFs are read in a limited child process (app.pdfsandbox.worker, app.parsers.pdf)."""

import sys
from pathlib import Path

import pytest

from app.parsers import pdf
from app.parsers.base import PasswordRequiredError
from app.pdfsandbox import worker


def tiny_pdf(pages: list[str]) -> bytes:
    """A valid PDF with one line of text per page, built by hand (synthetic)."""
    count = len(pages)
    objects = ["<< /Type /Catalog /Pages 2 0 R >>"]
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(count))
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {count} >>")
    for i, text in enumerate(pages):
        stream = f"BT /F1 12 Tf 20 200 Td ({text}) Tj ET"
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] /Contents {4 + 2 * i} 0 R "
            f"/Resources << /Font << /F1 {3 + 2 * count} 0 R >> >> >>"
        )
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    objects.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = b"%PDF-1.4\n"
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n".encode()
    xref_at = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{offset:010d} 00000 n \n" for offset in offsets).encode()
    trailer = f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_at}\n%%EOF\n"
    out += trailer.encode()
    return out


def test_a_real_child_reads_the_pages_and_recognises_a_pdf_that_is_not_a_cas() -> None:
    document = tiny_pdf(["NATIONAL PENSION SYSTEM", "second page"])

    result = pdf.layout_pages(document, ["unused"])
    assert [" ".join(p.split()) for p in result.pages] == ["NATIONAL PENSION SYSTEM", "second page"]
    assert result.password == ""
    assert pdf.read_cas(document, []) is None


def test_a_pdf_over_the_page_limit_is_refused_before_any_text_is_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(pdf, "MAX_PAGES", 1)
    with pytest.raises(pdf.PdfTooManyPages):
        pdf.layout_pages(tiny_pdf(["a", "b"]), [])


def test_an_unreadable_pdf_is_a_failure_that_names_only_the_error_type() -> None:
    with pytest.raises(pdf.PdfWorkerFailed, match="PdfminerException"):
        pdf.layout_pages(b"%PDF-1.4 not really", [])


def child(monkeypatch: pytest.MonkeyPatch, code: str) -> None:
    monkeypatch.setattr(pdf, "_COMMAND", [sys.executable, "-c", code])


def test_a_child_that_hangs_is_killed(monkeypatch: pytest.MonkeyPatch) -> None:
    child(monkeypatch, "import time; time.sleep(60)")
    monkeypatch.setattr(pdf, "TIMEOUT_SECONDS", 1)
    with pytest.raises(pdf.PdfTimeout):
        pdf.layout_pages(b"%PDF-", [])


def test_a_child_that_crashes_does_not_take_the_caller_down(monkeypatch: pytest.MonkeyPatch) -> None:
    child(monkeypatch, "import os; os.abort()")
    with pytest.raises(pdf.PdfWorkerFailed, match="exited with code"):
        pdf.layout_pages(b"%PDF-", [])


def test_the_child_sees_none_of_our_secrets_and_can_use_neither_much_memory_nor_files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    code = (
        "import json, os\n"
        "from app.pdfsandbox import worker\n"
        "worker._limit_resources()\n"
        "try:\n"
        "    bytearray(2 << 30)\n"
        "    memory = 'allowed'\n"
        "except MemoryError:\n"
        "    memory = 'refused'\n"
        "try:\n"
        f"    with open({str(tmp_path / 'written')!r}, 'w') as f:\n"
        "        f.write('x' * 100)\n"
        "    files = 'allowed'\n"
        "except OSError:\n"
        "    files = 'refused'\n"
        "environment = sorted(k for k in os.environ if k.startswith('ARTHASCOPE'))\n"
        "print(json.dumps({'status': 'ok', 'password': '', 'pages': [memory, files, *environment]}))\n"
    )
    child(monkeypatch, code)
    # The test session itself has the encryption key set (tests/conftest.py).
    assert pdf.layout_pages(b"%PDF-", []).pages == ["refused", "refused"]


def test_the_child_tries_each_password_and_tells_a_non_cas_from_a_cas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from casparser.exceptions import CASParseError, IncorrectPasswordError

    tried: list[str] = []

    def read(_file: object, password: str) -> None:
        tried.append(password)
        if password != "second":  # noqa: S105 - test value
            raise IncorrectPasswordError("bad")
        raise CASParseError("Could not identify the CAS issuer. Supported issuers are ...")

    monkeypatch.setattr("casparser.read_cas_pdf", read)
    monkeypatch.setattr(worker, "_page_count", lambda _pdf, _passwords: 1)

    assert worker.read_cas(b"%PDF-", ["first", "second"], 10) == {"status": "not_a_cas"}
    assert tried == ["", "first", "second"]  # an unencrypted PDF opens with the empty password
    assert worker.read_cas(b"%PDF-", ["first"], 10) == {"status": "password_required"}


def test_no_working_password_is_reported_as_a_password_problem(monkeypatch: pytest.MonkeyPatch) -> None:
    child(monkeypatch, 'print(\'{"status": "password_required"}\')')
    with pytest.raises(PasswordRequiredError):
        pdf.read_cas(b"%PDF-", ["x"])
