"""Import Git history into the database: validate, pseudonymize, then store.

The order matches the design in Chapter II: records that fail a rule go to the
``rejected_records`` table; names and e-mail addresses are replaced by a keyed hash before
anything is stored; only commit metadata and changed paths are kept.
"""

import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import insert
from sqlalchemy.orm import Session

from app.db.models import Commit, CommitFile, Contributor, Module, Project, RejectedRecord
from app.ingestion.git_import import (
    GitImportError,
    contributor_code,
    iter_commits,
    module_for_path,
    pseudonymize,
)
from app.services.projects import grant_all_members

MAX_COMMITS = 10_000
MAX_REJECTED_ROWS = 500  # keep the diagnostics table small; the totals are still reported
CHUNK = 5_000


def _chunks(rows: list[dict]):
    for start in range(0, len(rows), CHUNK):
        yield rows[start : start + CHUNK]


def import_git_project(
    db: Session,
    *,
    name: str,
    repo: Path,
    months: int,
    pseudonym_key: str,
    max_commits: int = MAX_COMMITS,
    grant_access_to_all: bool = False,
) -> dict:
    """Create a project from a local checkout. The caller commits the transaction."""
    since = datetime.now(UTC) - timedelta(days=months * 30)
    rejected: list[tuple[str, str]] = []
    contributors: dict[str, dict] = {}
    modules: dict[str, dict] = {}
    commits: list[dict] = []
    files: list[dict] = []
    codes: set[str] = set()
    truncated = False

    project = Project(
        name=name,
        source_type="git",
        description="Git commit metadata only. Source file contents are not imported.",
    )
    db.add(project)
    db.flush()

    for item in iter_commits(repo, since=since, rejected=rejected):
        if len(commits) >= max_commits:
            truncated = True
            break
        identity_hash = pseudonymize(item["identity"], pseudonym_key)
        contributor = contributors.get(identity_hash)
        if contributor is None:
            code = contributor_code(identity_hash)
            if code in codes:  # a 40-bit collision is very unlikely, but never corrupt data
                code = "D" + identity_hash[10:20].upper()
            codes.add(code)
            contributor = {
                "id": uuid.uuid4(),
                "project_id": project.id,
                "code": code,
                "identity_hash": identity_hash,
            }
            contributors[identity_hash] = contributor
        commit_id = uuid.uuid4()
        commits.append(
            {
                "id": commit_id,
                "project_id": project.id,
                "sha": item["sha"],
                "contributor_id": contributor["id"],
                "committed_at": item["committed_at"],
                "files_changed": len(item["paths"]),
                "is_merge": item["is_merge"],
            }
        )
        for path in item["paths"]:
            module_name = module_for_path(path)[:200]
            module = modules.get(module_name)
            if module is None:
                module = {"id": uuid.uuid4(), "project_id": project.id, "name": module_name}
                modules[module_name] = module
            files.append(
                {
                    "id": uuid.uuid4(),
                    "commit_id": commit_id,
                    "module_id": module["id"],
                    "path": path[:500],
                }
            )

    if not commits:
        raise GitImportError(
            "No usable commits were found in the selected time range"
            + (f" ({len(rejected)} records were rejected)." if rejected else ".")
        )

    # Parents before children, so foreign keys are always satisfied.
    for model, rows in (
        (Contributor, list(contributors.values())),
        (Module, list(modules.values())),
        (Commit, commits),
        (CommitFile, files),
    ):
        for chunk in _chunks(rows):
            db.execute(insert(model), chunk)

    reasons = Counter(reason.split(" (")[0] for _, reason in rejected)
    for key, reason in rejected[:MAX_REJECTED_ROWS]:
        db.add(RejectedRecord(project_id=project.id, source_key=key[:80], reason=reason[:200]))
    granted = grant_all_members(db, project.id) if grant_access_to_all else 0
    db.flush()
    return {
        "id": project.id,
        "name": project.name,
        "commits_imported": len(commits),
        "modules_found": len(modules),
        "contributors_pseudonymized": len(contributors),
        "rejected_records": len(rejected),
        "rejected_reasons": dict(reasons),
        "truncated": truncated,
        "data_label": "Git commit metadata only",
        "members_granted": granted,
    }
