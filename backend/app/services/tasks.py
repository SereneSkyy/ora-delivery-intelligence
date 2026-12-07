"""Store imported task records: create new ones, update existing ones by key."""

import uuid
from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Module, RejectedRecord, Task
from app.ingestion.git_import import module_for_path
from app.ingestion.task_import import RowError, TaskRow, read_tasks

MAX_REJECTED_ROWS = 500
MAX_EXAMPLES = 10


def _module_matcher(db: Session, project_id: uuid.UUID):
    """Match a module column value to a project module: exact name, then the longest module
    that is a prefix of a file path, then the path's two-level folder."""
    modules = {
        m.name: m.id for m in db.scalars(select(Module).where(Module.project_id == project_id))
    }
    by_length = sorted(modules, key=len, reverse=True)

    def match(value: str) -> uuid.UUID | None:
        text = value.strip().strip("/")
        if not text:
            return None
        if text in modules:
            return modules[text]
        for name in by_length:
            if text.startswith(name + "/"):
                return modules[name]
        return modules.get(module_for_path(text))

    return match


def import_tasks(db: Session, project_id: uuid.UUID, text: str) -> dict:
    """Validate and upsert tasks from CSV text. The caller commits the transaction."""
    rows, errors = read_tasks(text)
    match = _module_matcher(db, project_id)
    existing = {
        task.external_key: task
        for task in db.scalars(
            select(Task).where(
                Task.project_id == project_id,
                Task.external_key.in_([row.key for row in rows]),
            )
        )
    }
    created = updated = 0
    for row in rows:
        module_id = match(row.module) if row.module else None
        if row.module and module_id is None:
            errors.append(RowError(line=0, key=row.key, reason="Unknown module"))
            continue
        task = existing.get(row.key)
        if task is None:
            task = Task(project_id=project_id, external_key=row.key, is_demo=False)
            db.add(task)
            created += 1
        else:
            updated += 1
        _apply(task, row, module_id)

    for error in errors[:MAX_REJECTED_ROWS]:
        db.add(
            RejectedRecord(
                project_id=project_id,
                source_key=f"task:{error.key or 'line ' + str(error.line)}"[:80],
                reason=error.reason[:200],
            )
        )
    db.flush()
    return {
        "created": created,
        "updated": updated,
        "rejected": len(errors),
        "rejected_reasons": dict(Counter(error.reason for error in errors)),
        "rejected_examples": [
            {"line": str(error.line or ""), "key": error.key, "reason": error.reason}
            for error in errors[:MAX_EXAMPLES]
        ],
    }


def _apply(task: Task, row: TaskRow, module_id: uuid.UUID | None) -> None:
    task.title = row.title
    task.task_type = row.task_type
    task.status = row.status
    task.module_id = module_id
    task.estimate_hours = row.estimate_hours  # type: ignore[assignment]
    task.logged_hours = row.logged_hours  # type: ignore[assignment]
    task.opened_at = row.opened_at
    task.closed_at = row.closed_at
    task.due_at = row.due_at
    task.remaining_hours = row.remaining_hours  # type: ignore[assignment]
