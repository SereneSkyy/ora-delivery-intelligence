"""Writing to the audit log."""

import uuid

from sqlalchemy.orm import Session

from app.db.models import AuditLog


def write_audit(
    db: Session,
    *,
    action: str,
    user_id: uuid.UUID | None = None,
    ip: str | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    details: dict | None = None,
) -> None:
    """Add an audit entry. The caller commits, so the entry is saved with the same change."""
    db.add(
        AuditLog(
            action=action,
            user_id=user_id,
            ip_address=ip,
            target_type=target_type,
            target_id=target_id,
            details=details,
        )
    )
