"""CAS parser: CAMS/KFintech (mutual fund folios with history) and CDSL/NSDL (demat holdings).

See docs/design/03-cas-parser.md. PDFs are read in memory by `casparser`, in a limited child process
(`pdf.py`); nothing is written to disk.
Each layout lives in its own module: `cas_mf` (CAMS/KFintech), `cas_demat` (CDSL/NSDL accounts as casparser
reads them) and `cas_nsdl` (the NSDL section of a CDSL CAS, which casparser skips). Each has a pure `read_*`
function and a `store_*` function.
"""

import logging

from casparser.types import CASData
from sqlalchemy import select

from app.db.models import HoldingSnapshot
from app.domain import reconcile
from app.ingest.message import FetchedEmail
from app.parsers import cas_demat, cas_mf, cas_nsdl
from app.parsers import pdf as pdf_reader
from app.parsers.base import ParseContext

log = logging.getLogger(__name__)

VERSION = "4"  # 2: NSDL accounts inside a CDSL CAS. 3: ETFs/gold funds by name. 4: NCDs, closed holdings


def parse(email: FetchedEmail, ctx: ParseContext) -> bool:
    pdfs = [
        a.content
        for a in email.attachments
        if a.filename.lower().endswith(".pdf") or a.content[:5] == b"%PDF-"
    ]
    found = False
    for pdf in pdfs:
        read = pdf_reader.read_cas(pdf, ctx.passwords)
        if read is None:
            continue
        data, password = read
        if data.parse_warnings:
            log.warning("CAS parsed with %d warning(s)", len(data.parse_warnings))
        if isinstance(data, CASData):
            cas_mf.store_mf(ctx, cas_mf.read_mf(data))
        else:
            statement = cas_demat.read_demat(data)
            cas_demat.store_demat(ctx, statement)
            if not any((a.dp_id or "").upper().startswith("IN") for a in statement.accounts):
                section = cas_nsdl.read_nsdl_section(pdf_reader.layout_pages(pdf, [password]).pages)
                if section is not None:
                    cas_nsdl.store_nsdl_section(ctx, section, statement)
        found = True
    if found:
        touched = ctx.session.scalars(
            select(HoldingSnapshot.instrument_id)
            .where(HoldingSnapshot.source_ref == ctx.source_ref)
            .distinct()
        )
        reconcile.link_demat_mutual_funds(ctx.session, set(touched))
    return found
