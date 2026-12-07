"""Housekeeping that runs from the command line, usually on a schedule.

- ``purge_expired``: delete refresh tokens nobody can use any more and audit entries older
  than the retention period.
- ``provision_app_role``: create (or update) the least-privilege PostgreSQL account the API
  uses at run time. It can read and change rows but cannot create, alter or drop tables, and
  it can only *add* audit entries, never change or delete them. Run it as the database owner.
"""

from datetime import timedelta
from typing import cast

from sqlalchemy import CursorResult, Engine, delete, or_
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.timeutils import utcnow
from app.db.models import AuditLog, RefreshToken

MIN_APP_PASSWORD_LENGTH = 16


def purge_expired(db: Session) -> dict:
    """Remove expired or long-revoked refresh tokens and audit entries past retention.

    The two steps commit separately. The API's own database account may not delete audit
    entries (the log is append-only for it), so when this runs under that account the tokens
    are still cleaned and ``audit_entries_deleted`` is None: run it as the owner for both.
    """
    settings = get_settings()
    now = utcnow()
    revoked_before = now - timedelta(days=settings.revoked_token_retention_days)
    tokens = cast(
        CursorResult,
        db.execute(
            delete(RefreshToken).where(
                or_(RefreshToken.expires_at < now, RefreshToken.revoked_at < revoked_before)
            )
        ),
    ).rowcount
    db.commit()
    try:
        audit = cast(
            CursorResult,
            db.execute(
                delete(AuditLog).where(
                    AuditLog.created_at < now - timedelta(days=settings.audit_retention_days)
                )
            ),
        ).rowcount
        db.commit()
    except ProgrammingError:  # permission denied: not the owner account
        db.rollback()
        return {"refresh_tokens_deleted": tokens or 0, "audit_entries_deleted": None}
    return {"refresh_tokens_deleted": tokens or 0, "audit_entries_deleted": audit or 0}


def provision_app_role(engine: Engine, *, user: str, password: str) -> None:
    """Create or update the API's runtime role with row-level rights only (PostgreSQL)."""
    if engine.dialect.name != "postgresql":
        raise RuntimeError("Database roles can only be provisioned on PostgreSQL.")
    if len(password) < MIN_APP_PASSWORD_LENGTH:
        raise ValueError(
            f"APP_DB_PASSWORD must contain at least {MIN_APP_PASSWORD_LENGTH} characters."
        )
    from psycopg import sql

    role = sql.Identifier(user)
    with engine.begin() as connection:
        driver = connection.connection.driver_connection
        if driver is None:
            raise RuntimeError("No database connection is available.")
        cursor = driver.cursor()
        database = sql.Identifier(connection.engine.url.database or "")
        cursor.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (user,))
        verb = "ALTER" if cursor.fetchone() else "CREATE"
        cursor.execute(
            sql.SQL(verb + " ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {}").format(
                role, sql.Literal(password)
            )
        )
        statements = [
            "GRANT CONNECT ON DATABASE {db} TO {role}",
            "GRANT USAGE ON SCHEMA public TO {role}",
            "REVOKE CREATE ON SCHEMA public FROM {role}",
            "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {role}",
            "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {role}",
            # The audit trail is append-only for the application.
            "REVOKE UPDATE, DELETE, TRUNCATE ON TABLE audit_log FROM {role}",
            # Only the owner moves the schema version.
            "REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON TABLE alembic_version FROM {role}",
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
            "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {role}",
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO {role}",
        ]
        for statement in statements:
            cursor.execute(sql.SQL(statement).format(db=database, role=role))
