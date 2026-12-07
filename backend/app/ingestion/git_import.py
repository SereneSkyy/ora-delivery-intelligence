"""Read commit metadata from a local Git checkout without reading file contents.

What this module returns for every commit: a stable author identity (used only to build a
keyed pseudonym, never stored), the author date, whether it is a merge and the changed
file paths. It never reads blobs, so a "blobless" clone is enough.

Records that fail a validation rule are not silently dropped: they are reported through the
``rejected`` list so the importer can store a safe diagnostic row (no names, no content).
"""

import hashlib
import hmac
import re
import subprocess  # nosec B404
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath

MAX_FILES_PER_COMMIT = 300  # bigger commits are bulk changes (renames, reformatting, vendoring)
FUTURE_TOLERANCE = timedelta(days=1)  # clock skew allowed before a commit date is "impossible"

# A line that starts with this control character marks the beginning of a commit header.
# Git never prints it inside a path, so it is a safe record separator.
_RECORD_START = "\x01"
_FIELD_SEP = "\x00"
# Git expands %x01 / %x00 itself; control characters cannot be passed on a command line.
_LOG_FORMAT = "%x01%H%x00%aN%x00%aE%x00%aI%x00%P"

_BOT_PATTERN = re.compile(r"(\[bot\]|dependabot|renovate|github-actions|pre-commit-ci)", re.I)
_NOREPLY_PATTERN = re.compile(r"^(?:\d+\+)?([^@]+)@users\.noreply\.github\.com$", re.I)


class GitImportError(RuntimeError):
    """Raised when a repository cannot be safely read."""


def pseudonymize(identity: str, key: str) -> str:
    """Return the keyed hash (HMAC-SHA256) of an identity. The same input and key always give
    the same value; without the key it cannot be reversed or recognised."""
    return hmac.new(key.encode(), identity.strip().lower().encode(), hashlib.sha256).hexdigest()


def contributor_code(identity_hash: str) -> str:
    """A short, readable label such as ``D3FA91C20B`` derived from the keyed hash."""
    return f"D{identity_hash[:10].upper()}"


def normalize_identity(name: str, email: str) -> str:
    """Pick one stable string per person.

    Git hosting "no-reply" addresses (``12345+alice@users.noreply.github.com``) collapse to
    the login. Otherwise the e-mail is used, falling back to the name. ``git log`` already
    applies a repository's ``.mailmap`` because the format below uses ``%aN`` and ``%aE``.
    """
    email = (email or "").strip().lower()
    match = _NOREPLY_PATTERN.match(email)
    if match:
        return f"github:{match.group(1).lower()}"
    return email or (name or "").strip().lower()


def is_bot(name: str, email: str) -> bool:
    return bool(_BOT_PATTERN.search(f"{name} {email}"))


def _git(repo: Path, *args: str) -> str:
    try:
        # Arguments are fixed by this module; repo is an explicitly supplied local path.
        # "git" is resolved from PATH on purpose (installed in the container image).
        result = subprocess.run(  # noqa: S603  # nosec B603 B607
            ["git", "-c", "core.quotepath=off", "-C", str(repo), *args],  # noqa: S607
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
        )
    except FileNotFoundError as exc:
        raise GitImportError("Git is not installed where the API is running.") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or "").strip().splitlines()[-1:] or ["unknown error"]
        raise GitImportError(f"Git could not read the repository ({detail[0][:160]}).") from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise GitImportError("Unable to read repository metadata.") from exc
    return result.stdout


def module_for_path(path: str) -> str:
    """Group a changed file by its directory, two levels deep at most.

    ``django/db/models/query.py`` -> ``django/db``; ``docs/conf.py`` -> ``docs``;
    ``setup.py`` -> ``(root)``. A file name is never treated as a module.
    """
    directories = PurePosixPath(path).parts[:-1]
    if not directories:
        return "(root)"
    return "/".join(directories[:2])


def _parse_header(line: str) -> tuple[str, str, str, datetime, bool] | None:
    fields = line[len(_RECORD_START) :].split(_FIELD_SEP)
    if len(fields) != 5:
        return None
    sha, name, email, stamp, parents = fields
    try:
        when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    # Git prints the author's local time (for example +05:45 in Kathmandu). Store UTC only:
    # some databases (SQLite in the tests) silently drop the offset, which would shift every
    # commit by the author's time zone and could even place it in the future.
    when = when.replace(tzinfo=UTC) if when.tzinfo is None else when.astimezone(UTC)
    return sha, name, email, when, len(parents.split()) > 1


def _blocks(raw: str) -> Iterator[tuple[str, list[str]]]:
    """Split ``git log`` output into (header line, changed paths) pairs."""
    header: str | None = None
    paths: list[str] = []
    for line in raw.splitlines():
        if line.startswith(_RECORD_START):
            if header is not None:
                yield header, paths
            header, paths = line, []
        elif line.strip() and header is not None:
            paths.append(line.strip())
    if header is not None:
        yield header, paths


def iter_commits(
    repo_path: str | Path,
    *,
    since: datetime,
    rejected: list[tuple[str, str]] | None = None,
    max_files_per_commit: int = MAX_FILES_PER_COMMIT,
    now: datetime | None = None,
) -> Iterator[dict]:
    """Yield validated commit metadata, newest first.

    Records that fail validation are appended to ``rejected`` as ``(short sha, reason)``.
    """
    repo = Path(repo_path).expanduser().resolve()
    if not repo.is_dir() or not ((repo / ".git").exists() or (repo / "HEAD").exists()):
        raise GitImportError("Repository path must point to a local Git checkout.")
    current = now or datetime.now(UTC)
    stamp = since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    raw = _git(
        repo,
        "log",
        f"--since={stamp}",
        f"--format={_LOG_FORMAT}",
        "--name-only",
        "--no-renames",
    )
    sink = rejected if rejected is not None else []
    for header_line, paths in _blocks(raw):
        parsed = _parse_header(header_line)
        if parsed is None:
            sink.append(("unknown", "Malformed commit header"))
            continue
        sha, name, email, when, is_merge = parsed
        short = sha[:12]
        identity = normalize_identity(name, email)
        if not identity:
            sink.append((short, "Commit has no author identity"))
            continue
        if is_bot(name, email):
            sink.append((short, "Automated (bot) author"))
            continue
        if when > current + FUTURE_TOLERANCE:
            sink.append((short, "Commit date is in the future"))
            continue
        unique_paths = sorted(set(paths))
        if len(unique_paths) > max_files_per_commit:
            sink.append((short, f"Bulk change ({len(unique_paths)} files)"))
            continue
        yield {
            "sha": sha,
            "identity": identity,
            "committed_at": when,
            "paths": unique_paths,
            "is_merge": is_merge,
        }
