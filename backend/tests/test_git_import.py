"""The importer is tested against a real, temporary Git repository."""

import os
import subprocess
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.db.models import Commit, CommitFile, Contributor, RejectedRecord
from app.ingestion.git_import import iter_commits, normalize_identity, pseudonymize
from app.services.importer import import_git_project

KEY = "k" * 40


def git(repo, *args, env=None):
    full_env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, **(env or {})}
    subprocess.run(  # noqa: S603
        ["git", "-C", str(repo), *args],  # noqa: S607
        check=True,
        capture_output=True,
        env=full_env,
    )


def commit(repo, name, email, files, message="c"):
    for path in files:
        target = repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a") as handle:
            handle.write("x\n")
    git(repo, "add", ".")
    git(
        repo,
        "-c", f"user.name={name}", "-c", f"user.email={email}",
        "commit", "-q", "-m", message,
    )  # fmt: skip


@pytest.fixture()
def repo(tmp_path):
    path = tmp_path / "repo"
    path.mkdir()
    git(path, "init", "-q")
    commit(path, "Alice Anderson", "alice@corp.example", ["pkg/db/a.py", "setup.py"])
    commit(path, "Alice Anderson", "alice@corp.example", ["pkg/db/b.py"])
    commit(path, "Bob Brown", "bob@corp.example", ["docs/index.rst"])
    commit(path, "dependabot[bot]", "bot@users.noreply.github.com", ["requirements.txt"])
    commit(path, "Carol", "carol@corp.example", [f"vendor/lib/f{i}.py" for i in range(5)])
    return path


def test_every_commit_is_read_with_its_paths(repo):
    rejected = []
    items = list(iter_commits(repo, since=datetime.now(UTC) - timedelta(days=1), rejected=rejected))
    assert len(items) == 4  # the bot commit is rejected
    assert [r[1] for r in rejected] == ["Automated (bot) author"]
    by_paths = {tuple(i["paths"]) for i in items}
    assert ("pkg/db/a.py", "setup.py") in by_paths
    assert all(i["paths"] for i in items)


def test_bulk_commits_are_rejected_not_counted(repo):
    rejected = []
    items = list(
        iter_commits(
            repo,
            since=datetime.now(UTC) - timedelta(days=1),
            rejected=rejected,
            max_files_per_commit=4,
        )
    )
    assert any(reason.startswith("Bulk change") for _, reason in rejected)
    assert len(items) == 3


def test_future_dated_commits_are_rejected(repo):
    rejected = []
    items = list(
        iter_commits(
            repo,
            since=datetime.now(UTC) - timedelta(days=1),
            rejected=rejected,
            now=datetime.now(UTC) - timedelta(days=30),
        )
    )
    assert items == []
    assert {reason for _, reason in rejected} >= {"Commit date is in the future"}


def test_pseudonyms_are_stable_keyed_and_not_the_identity():
    first = pseudonymize("alice@corp.example", KEY)
    assert first == pseudonymize(" ALICE@corp.example ", KEY)
    assert first != pseudonymize("alice@corp.example", "z" * 40)
    assert "alice" not in first


def test_github_noreply_addresses_collapse_to_one_person():
    one = normalize_identity("A", "12345+alice@users.noreply.github.com")
    two = normalize_identity("Alice", "alice@users.noreply.github.com")
    assert one == two == "github:alice"


def test_import_stores_codes_only_and_logs_rejections(db_session, repo):
    result = import_git_project(
        db_session, name="Real", repo=repo, months=1, pseudonym_key=KEY, max_commits=100
    )
    db_session.commit()
    assert result["commits_imported"] == 4
    assert result["contributors_pseudonymized"] == 3
    assert result["rejected_records"] == 1
    assert db_session.scalar(select(func.count(RejectedRecord.id))) == 1
    assert db_session.scalar(select(func.count(Commit.id))) == 4
    modules = {row[0] for row in db_session.execute(select(CommitFile.path)).all()}
    assert "pkg/db/a.py" in modules
    # Nothing readable about a person is in the database.
    for contributor in db_session.scalars(select(Contributor)):
        assert contributor.code.startswith("D")
        assert "alice" not in contributor.code.lower()
        assert "alice" not in contributor.identity_hash
