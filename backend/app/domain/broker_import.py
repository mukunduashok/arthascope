"""Entry point for importing a Groww export: see `app.domain.groww` for what an import does.

`import_file` takes the rows a reader produced (`app.parsers.groww.import_groww` reads the bytes first)."""

from sqlalchemy.orm import Session

from app.domain.groww import common, funds, stocks
from app.domain.groww.common import BrokerImportError
from app.domain.groww.files import FileKind, GrowwFile
from app.domain.groww.report import Item, Report

__all__ = ["BrokerImportError", "FileKind", "Item", "Report", "import_file"]

_KIND_LABELS = {
    "stocks_holdings": "stocks holdings statement",
    "stocks_orders": "stocks transaction history",
    "mf_holdings": "mutual fund holdings statement",
    "mf_orders": "mutual fund transaction history",
}

_IMPORTS = {
    "stocks_orders": stocks.import_orders,
    "stocks_holdings": stocks.import_holdings,
    "mf_orders": funds.import_orders,
    "mf_holdings": funds.import_holdings,
}


def import_file(session: Session, f: GrowwFile, expect: FileKind | None = None) -> Report:
    """Import one file. `expect` (what the user chose) refuses a file of another kind before importing."""
    if expect is not None and f.kind != expect:
        raise BrokerImportError(f"This is a {_KIND_LABELS[f.kind]}, not a {_KIND_LABELS[expect]}")
    return _IMPORTS[f.kind](session, common.person(session, f.holder), f)
