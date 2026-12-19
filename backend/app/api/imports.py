from fastapi import APIRouter, HTTPException, UploadFile, status

from app.analytics.networth import save_valuation
from app.api.deps import MAX_CSV_BYTES, MAX_STATEMENT_BYTES, CipherDep, SessionDep, read_upload
from app.core.time import today_ist
from app.domain import broker_import
from app.domain.groww.files import FileKind
from app.ingest import file_import
from app.parsers import fincoach, groww

router = APIRouter(prefix="/api", tags=["imports"])


@router.post("/categories/import-fincoach")
def import_fincoach(file: UploadFile, session: SessionDep) -> dict[str, int]:
    """Learn categories and merchant names from a financial-coach CSV export (nothing else is imported)."""
    data = read_upload(file, MAX_CSV_BYTES)
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Not a UTF-8 CSV file") from None
    stats = fincoach.import_csv(session, text)
    session.commit()
    return stats


@router.post("/imports/broker/groww")
def import_groww(
    file: UploadFile, session: SessionDep, expect: FileKind | None = None
) -> broker_import.Report:
    """Upload one Groww export (xlsx): stocks or mutual fund holdings statement, or order history. The kind is
    detected from the file; `expect` rejects a file of another kind. The response reconciles it with what the
    app held. Today's net worth is stored again afterwards."""
    data = read_upload(file, MAX_STATEMENT_BYTES)
    try:
        report = groww.import_groww(session, data, expect)
    except broker_import.BrokerImportError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    save_valuation(session, today_ist())
    session.commit()
    return report


@router.post("/imports/{source}")
def import_statement(source: str, file: UploadFile, session: SessionDep, cipher: CipherDep) -> dict[str, str]:
    """Upload a statement handled by an email source's parser, e.g. `nps` (full-history NPS statement) or
    `cams_cas` / `cdsl_cas`. Uses that source's stored PDF passwords. When something was imported, today's
    net worth is stored again."""
    data = read_upload(file, MAX_STATEMENT_BYTES)
    try:
        outcome = file_import.import_file(
            session, cipher, source_name=source, filename=file.filename or "upload", content=data
        )
    except file_import.FileImportError as exc:
        session.commit()  # a file that failed to parse is remembered, not retried until the parser changes
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    if outcome == "imported":
        save_valuation(session, today_ist())
    session.commit()
    if outcome == "needs_password":
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Add a password for '{source}' first.")
    return {"status": outcome}
