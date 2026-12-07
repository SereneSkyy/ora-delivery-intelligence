"""Read task records from a CSV export (Jira, GitHub, a spreadsheet) and validate them.

This is the connector that replaces the synthetic tasks with real ones. It accepts the
column names of a Jira CSV export as well as plain names, so an export can usually be
uploaded unchanged. Only work-item metadata is read; assignee and reporter columns are
ignored on purpose, so no personal names enter the database.

Columns (case-insensitive; the first matching alias wins):

=================  ==============================================  ==========================
Field              Accepted column names                           Notes
=================  ==============================================  ==========================
key (required)     key, issue key, external_key, id                up to 40 characters
title (required)   title, summary
type               type, issue type, task_type                     bug / feature / maintenance
status (required)  status                                          done, closed, resolved... = done
module             module, component, components, component/s,     an existing module name or a
                   path                                            file path inside it
estimate_hours     estimate_hours, estimate                        hours
estimate (Jira)    original estimate, timeoriginalestimate         seconds (Jira's unit)
logged_hours       logged_hours, hours_spent                       hours
logged (Jira)      time spent, timespent                           seconds
opened_at (req.)   opened_at, created                              ISO 8601 or Jira date
closed_at          closed_at, resolved, resolutiondate             required when status is done
=================  ==============================================  ==========================
"""

import csv
import io
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

MAX_ROWS = 20_000
FUTURE_TOLERANCE = timedelta(days=1)

DONE_STATUSES = {"done", "closed", "resolved", "complete", "completed", "released", "fixed"}

_ALIASES: dict[str, tuple[str, ...]] = {
    "key": ("key", "issue key", "external_key", "id"),
    "title": ("title", "summary"),
    "type": ("type", "issue type", "task_type"),
    "status": ("status",),
    "module": ("module", "component", "components", "component/s", "path"),
    "estimate_hours": ("estimate_hours", "estimate"),
    "estimate_seconds": ("original estimate", "timeoriginalestimate"),
    "logged_hours": ("logged_hours", "hours_spent"),
    "logged_seconds": ("time spent", "timespent"),
    "opened_at": ("opened_at", "created"),
    "closed_at": ("closed_at", "resolved", "resolutiondate"),
    "due_at": ("due_at", "due date", "duedate", "due"),
    "remaining_hours": ("remaining_hours",),
    "remaining_seconds": ("remaining estimate", "timeestimate"),
}

_DATE_FORMATS = (
    "%d/%b/%y %I:%M %p",  # Jira default: 07/Dec/26 10:15 AM
    "%d/%b/%Y %I:%M %p",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
    "%d/%m/%Y %H:%M",
    "%d/%m/%Y",
)


class TaskFileError(ValueError):
    """The file as a whole cannot be read (no header, missing required columns...)."""


@dataclass
class TaskRow:
    key: str
    title: str
    task_type: str
    status: str
    module: str
    estimate_hours: float | None
    logged_hours: float | None
    opened_at: datetime
    closed_at: datetime | None
    due_at: datetime | None = None
    remaining_hours: float | None = None


@dataclass
class RowError:
    line: int
    key: str
    reason: str


def normalize_type(value: str) -> str:
    text = value.strip().lower()
    if "bug" in text or "defect" in text or "incident" in text:
        return "bug"
    if any(word in text for word in ("story", "feature", "epic", "improvement", "enhancement")):
        return "feature"
    return "maintenance"  # tasks, chores, sub-tasks and anything unlabelled


def parse_datetime(value: str) -> datetime | None:
    """ISO 8601 or a common export format; times without a zone are treated as UTC."""
    text = value.strip()
    if not text:
        return None
    parsed = _parse_any(text)
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def _parse_any(text: str) -> datetime:
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        pass
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt)  # noqa: DTZ007 - the caller adds the zone
        except ValueError:
            continue
    raise ValueError(f"Unrecognised date '{text[:40]}'")


def _number(value: str, *, label: str) -> float | None:
    text = value.strip().replace(",", "")
    if not text:
        return None
    try:
        number = float(text)
    except ValueError:
        raise ValueError(f"{label} is not a number") from None
    if number < 0:
        raise ValueError(f"{label} is negative")
    return number


def _columns(header: list[str]) -> dict[str, str]:
    lowered = {name.strip().lower(): name for name in header if name}
    found: dict[str, str] = {}
    for field, aliases in _ALIASES.items():
        for alias in aliases:
            if alias in lowered:
                found[field] = lowered[alias]
                break
    missing = [f for f in ("key", "title", "status", "opened_at") if f not in found]
    if missing:
        raise TaskFileError("Missing required column(s): " + ", ".join(missing) + ".")
    return found


def _hours(
    row: dict, columns: dict[str, str], hours_field: str, seconds_field: str
) -> float | None:
    if hours_field in columns:
        return _number(row.get(columns[hours_field]) or "", label=hours_field)
    if seconds_field in columns:
        seconds = _number(row.get(columns[seconds_field]) or "", label=seconds_field)
        return None if seconds is None else round(seconds / 3600, 2)
    return None


def _parse_row(row: dict, columns: dict[str, str], now: datetime) -> TaskRow:
    def get(field: str) -> str:
        return (row.get(columns[field]) or "").strip() if field in columns else ""

    key = get("key")
    if not key:
        raise ValueError("Missing key")
    if len(key) > 40:
        raise ValueError("Key longer than 40 characters")
    title = get("title")
    if not title:
        raise ValueError("Missing title")
    opened = parse_datetime(get("opened_at"))
    if opened is None:
        raise ValueError("Missing created date")
    closed = parse_datetime(get("closed_at"))
    if opened > now + FUTURE_TOLERANCE or (closed and closed > now + FUTURE_TOLERANCE):
        raise ValueError("Date is in the future")
    done = get("status").lower() in DONE_STATUSES
    if done and closed is None:
        raise ValueError("Done task has no resolved date")
    if closed is not None and closed < opened:
        raise ValueError("Resolved before it was created")
    estimate = _hours(row, columns, "estimate_hours", "estimate_seconds")
    if estimate == 0:
        estimate = None  # "no estimate", not "zero hours"
    return TaskRow(
        key=key,
        title=title[:300],
        task_type=normalize_type(get("type")),
        status="done" if done else "open",
        module=get("module"),
        estimate_hours=estimate,
        logged_hours=_hours(row, columns, "logged_hours", "logged_seconds"),
        opened_at=opened,
        closed_at=closed if done else None,
        due_at=parse_datetime(get("due_at")),
        remaining_hours=None
        if done
        else _hours(row, columns, "remaining_hours", "remaining_seconds"),
    )


def read_tasks(text: str, *, now: datetime | None = None) -> tuple[list[TaskRow], list[RowError]]:
    """Parse CSV text into valid rows and per-row errors. Raises ``TaskFileError`` if the
    file itself is unusable."""
    current = now or datetime.now(UTC)
    sample = text.lstrip("﻿")
    reader = csv.DictReader(io.StringIO(sample))
    if not reader.fieldnames:
        raise TaskFileError("The file has no header row.")
    columns = _columns(list(reader.fieldnames))
    rows: list[TaskRow] = []
    errors: list[RowError] = []
    seen: set[str] = set()
    for line, row in enumerate(reader, start=2):
        if line - 1 > MAX_ROWS:
            raise TaskFileError(f"Files are limited to {MAX_ROWS} rows; split the export.")
        key = (row.get(columns["key"]) or "").strip()[:40]
        try:
            parsed = _parse_row(row, columns, current)
        except ValueError as exc:
            errors.append(RowError(line=line, key=key, reason=str(exc)))
            continue
        if parsed.key in seen:
            errors.append(RowError(line=line, key=key, reason="Duplicate key in file"))
            continue
        seen.add(parsed.key)
        rows.append(parsed)
    return rows, errors
