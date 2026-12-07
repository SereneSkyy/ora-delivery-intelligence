"""High-risk task alerts: one digest e-mail per project, never the same task twice."""

import smtplib
import uuid
from email.message import EmailMessage

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import Alert, Project, ProjectMember, User
from app.services.app_settings import current_threshold
from app.services.risk import assess_open_tasks


class AlertDeliveryError(RuntimeError):
    pass


def recipients_for(db: Session, project_id: uuid.UUID) -> list[str]:
    """Active project managers assigned to the project; the configured address if none."""
    emails = db.scalars(
        select(User.email)
        .join(ProjectMember, ProjectMember.user_id == User.id)
        .where(
            ProjectMember.project_id == project_id,
            User.role == "project_manager",
            User.is_active,
        )
        .order_by(User.email)
    ).all()
    return list(emails) or [get_settings().alert_recipient]


def _send(message: EmailMessage) -> None:
    settings = get_settings()
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=5) as smtp:
            smtp.send_message(message)
    except (OSError, smtplib.SMTPException) as exc:
        raise AlertDeliveryError("Could not deliver alerts. Check the mail server.") from exc


def check_and_send_alerts(db: Session) -> dict:
    """Find open tasks at or above the threshold that have not been alerted yet, send one
    digest per project, and only then record them (so a mail failure causes no silent loss)."""
    threshold = current_threshold(db)
    new_alerts = sent = failed = 0
    for project in db.scalars(select(Project).order_by(Project.name)).all():
        already = set(db.scalars(select(Alert.task_id).where(Alert.project_id == project.id)))
        fresh = [
            item
            for item in assess_open_tasks(db, project.id)
            if item["probability"] >= threshold and item["task"].id not in already
        ]
        if not fresh:
            continue
        fresh.sort(key=lambda item: item["probability"], reverse=True)
        lines = [f"{project.name}: {len(fresh)} open task(s) at or above {threshold}% risk.\n"]
        for item in fresh:
            task = item["task"]
            lines.append(
                f"- {task.external_key} {task.title} [{item['module']}] "
                f"{item['probability']:.0f}% ({item['source']})"
            )
            lines.extend(f"    * {reason}" for reason in item["reasons"][:2])
        message = EmailMessage()
        message["Subject"] = f"Ora Delivery Intelligence: {len(fresh)} high-risk task(s)"
        message["From"] = get_settings().alert_sender
        message["To"] = ", ".join(recipients_for(db, project.id))
        message.set_content("\n".join(lines) + "\n\nThis is a planning signal, not a verdict.\n")
        try:
            _send(message)
        except AlertDeliveryError:
            failed += 1
            continue
        for item in fresh:
            db.add(
                Alert(
                    project_id=project.id,
                    task_id=item["task"].id,
                    risk_score=round(item["probability"], 2),
                )
            )
        db.commit()
        new_alerts += len(fresh)
        sent += 1
    if failed and not sent:
        raise AlertDeliveryError("Could not deliver alerts. Check the mail server.")
    return {
        "threshold": threshold,
        "new_alerts": new_alerts,
        "emails_sent": sent,
        "failed_projects": failed,
    }
