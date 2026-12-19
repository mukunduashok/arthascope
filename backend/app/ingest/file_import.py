"""Import an uploaded statement (PDF/CSV) through the same parser its email source uses.

Content is parsed in memory and not stored; `imported_file` keeps only the file's SHA-256 and outcome, so
the same file is never imported twice (unless the parser has improved since). Does not commit, not even when
raising FileImportError for a file that failed to parse: the caller commits so the failure is remembered.
"""

import hashlib
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.crypto import Cipher
from app.db.enums import ImportedFileKind
from app.db.models import EmailSource, EmailStatus, ImportedFile
from app.ingest.message import Attachment, FetchedEmail
from app.ingest.passwords import passwords_for
from app.ingest.runner import run_parser
from app.parsers import PARSERS, ParseContext

_KIND = {"cas": ImportedFileKind.CAS, "nps": ImportedFileKind.NPS_STATEMENT}
UPLOAD_PARSERS = frozenset(_KIND)  # the parsers whose documents can be uploaded as files

type Outcome = Literal["imported", "nothing_found", "already_imported", "needs_password"]


class FileImportError(ValueError):
    """The file could not be imported (unknown source, parse failure)."""


def import_file(
    session: Session, cipher: Cipher, *, source_name: str, filename: str, content: bytes
) -> Outcome:
    source = session.get(EmailSource, source_name)
    parser = PARSERS.get(source.parser) if source else None
    if source is None or parser is None:
        raise FileImportError(f"No parser for source {source_name!r}")
    sha = hashlib.sha256(content).hexdigest()
    previous = session.get(ImportedFile, sha)
    if previous and previous.status == EmailStatus.PARSED and previous.parser_version == parser.version:
        return "already_imported"

    as_email = FetchedEmail(
        gmail_id=f"file-{sha[:16]}",
        received_at=datetime.now(UTC),
        sender="upload",
        subject=filename,
        text="",
        html="",
        attachments=[Attachment(filename, "application/octet-stream", content)],
    )
    ctx = ParseContext(
        session=session,
        passwords=passwords_for(session, cipher, source.name),
        source_ref=f"file:{sha}",
        cipher=cipher,
    )
    outcome: Outcome
    result = run_parser(session, parser, as_email, ctx)
    match result.status:
        case EmailStatus.PARSED:
            outcome = "imported"
        case EmailStatus.IGNORED:
            outcome = "nothing_found"
        case _:
            outcome = "needs_password"
    row = {
        "sha256": sha,
        "kind": _KIND.get(source.parser, ImportedFileKind.OTHER),
        "status": result.status,
        "parser_version": parser.version,
        "error_code": result.error_code,
        "processed_at": datetime.now(UTC),
    }
    stmt = insert(ImportedFile).values(row)
    session.execute(
        stmt.on_conflict_do_update(index_elements=["sha256"], set_={k: stmt.excluded[k] for k in row})
    )
    session.flush()
    if result.error_code:
        raise FileImportError(f"Could not read this file ({result.error_code}).")
    return outcome
