"""The Alembic revision of a database and of this code, so a backup is never restored into an older app."""

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.orm import Session


def database_revision(session: Session) -> str:
    return str(session.scalar(text("SELECT version_num FROM alembic_version")) or "")


def code_head() -> str:
    head = ScriptDirectory.from_config(Config("alembic.ini")).get_current_head()
    return head or ""
