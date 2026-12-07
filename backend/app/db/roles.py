"""The restricted database role the API and worker connect as.

Run by the `migrate` service after `alembic upgrade head`, as the database owner. The owner creates the tables
and the `vector` extension; the API and worker only read and write rows, so a compromise of them cannot alter
the schema. Idempotent: it also applies a changed password and covers tables added by new migrations.
"""

import sys

from sqlalchemy import Connection, create_engine, text

from app.core.config import get_settings

APP_ROLE = "arthascope_app"


def ensure_app_role(conn: Connection, password: str, *, role_name: str = APP_ROLE) -> None:
    exists = conn.scalar(text("SELECT 1 FROM pg_roles WHERE rolname = :name"), {"name": role_name})
    verb = "ALTER" if exists else "CREATE"
    # format() quotes the identifier and the password on the server, so no value is spliced into SQL here.
    statement = conn.scalar(
        text("SELECT format(:template, CAST(:name AS text), CAST(:password AS text))"),
        {
            "template": f"{verb} ROLE %I LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD %L",
            "name": role_name,
            "password": password,
        },
    )
    if not statement:
        raise RuntimeError(f"The database built no {verb} ROLE statement")
    conn.exec_driver_sql(statement.replace("%", "%%"))
    role = conn.scalar(text("SELECT quote_ident(:name)"), {"name": role_name})
    database = conn.scalar(text("SELECT quote_ident(current_database())"))
    for grant in (
        f"GRANT CONNECT ON DATABASE {database} TO {role}",
        f"GRANT USAGE ON SCHEMA public TO {role}",
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {role}",
        f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {role}",
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {role}",
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO {role}",
    ):
        conn.exec_driver_sql(grant)


def main() -> None:
    settings = get_settings()
    password = settings.app_db_password.get_secret_value()
    if not password:
        sys.exit("ARTHASCOPE_APP_DB_PASSWORD is not set; add it to .env (see README).")
    engine = create_engine(settings.database_url)
    with engine.begin() as conn:
        ensure_app_role(conn, password)
    engine.dispose()
    print(f"Database role {APP_ROLE} is ready.")


if __name__ == "__main__":
    main()
