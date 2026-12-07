"""Create the clearly synthetic demonstration project.

Module names echo Django's layout, but contributors D001..D004 and every commit are invented.
Concentration differs per module so the dashboard has a real spread from low to high risk.
"""

import hashlib
import random
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.db.models import Commit, CommitFile, Contributor, Module, Project, Task
from app.ingestion.synthetic_tasks import generate_tasks
from app.services.projects import grant_all_members
from app.services.risk import History, risk_as_of

# module -> share of commits by D001..D004
DEMO_MODULES: dict[str, tuple[float, float, float, float]] = {
    "django/db": (0.92, 0.08, 0.0, 0.0),
    "django/core": (0.85, 0.15, 0.0, 0.0),
    "django/template": (0.55, 0.25, 0.20, 0.0),
    "django/forms": (0.60, 0.30, 0.10, 0.0),
    "django/contrib/admin": (0.40, 0.30, 0.20, 0.10),
    "docs": (0.35, 0.30, 0.20, 0.15),
    "django/http": (0.30, 0.30, 0.20, 0.20),
    "tests": (0.25, 0.25, 0.25, 0.25),
}
COMMITS_PER_MODULE = 36


def _owners(weights: tuple[float, ...], total: int, rng: random.Random) -> list[int]:
    counts = [round(w * total) for w in weights]
    counts[0] += total - sum(counts)
    owners = [index for index, count in enumerate(counts) for _ in range(count)]
    rng.shuffle(owners)
    return owners


def create_demo_project(
    db: Session, *, name: str, task_count: int, grant_access_to_all: bool = False
) -> dict:
    """Create the project, commits and tasks. The caller commits the transaction.

    Only administrators can see the project unless ``grant_access_to_all`` is set.
    """
    now = datetime.now(UTC)
    rng = random.Random(490)  # noqa: S311  # nosec B311
    project = Project(
        name=name,
        source_type="demo",
        description="Synthetic task and commit data joined to Django-style module names.",
    )
    db.add(project)
    db.flush()
    contributors = []
    for index in range(4):
        person = Contributor(
            project_id=project.id,
            code=f"D{index + 1:03d}",
            identity_hash=hashlib.sha256(f"synthetic-demo-{index + 1}".encode()).hexdigest(),
        )
        contributors.append(person)
        db.add(person)
    modules = {n: Module(project_id=project.id, name=n) for n in DEMO_MODULES}
    db.add_all(modules.values())
    db.flush()

    histories: dict[str, History] = {}
    for module_index, (module_name, weights) in enumerate(DEMO_MODULES.items()):
        history: History = []
        for position, owner in enumerate(_owners(weights, COMMITS_PER_MODULE, rng)):
            when = now - timedelta(days=position * 29 + module_index * 3 + rng.randint(0, 9))
            commit = Commit(
                project_id=project.id,
                sha=hashlib.sha256(f"{project.id}:{module_name}:{position}".encode()).hexdigest()[
                    :40
                ],
                contributor_id=contributors[owner].id,
                committed_at=when,
                files_changed=1,
            )
            db.add(commit)
            db.flush()
            db.add(
                CommitFile(
                    commit_id=commit.id,
                    module_id=modules[module_name].id,
                    path=f"{module_name}/sample_{position:02d}.py",
                )
            )
            history.append((commit.id or uuid.uuid4(), contributors[owner].code, when))
        histories[module_name] = history

    def risk_at(module_name: str, when: datetime) -> float:
        return risk_as_of(histories[module_name], when)["risk_score"]

    # Due dates come from their own generator so the rest of the demo stays identical.
    due_rng = random.Random(4901)  # noqa: S311  # nosec B311
    for item in generate_tasks(list(DEMO_MODULES), count=task_count, risk_at=risk_at, now=now):
        due_at = None
        if item["status"] != "done" and due_rng.random() < 0.85:
            due_at = (now + timedelta(days=due_rng.randint(-4, 21))).replace(
                hour=17, minute=0, second=0, microsecond=0
            )
        db.add(
            Task(
                project_id=project.id,
                module_id=modules[item["module"]].id,
                external_key=item["external_key"],
                title=item["title"],
                task_type=item["task_type"],
                status=item["status"],
                estimate_hours=item["estimate_hours"],
                logged_hours=item["logged_hours"],
                opened_at=item["opened_at"],
                closed_at=item["closed_at"],
                due_at=due_at,
                is_demo=True,
            )
        )
    granted = grant_all_members(db, project.id) if grant_access_to_all else 0
    db.flush()
    return {
        "id": project.id,
        "name": project.name,
        "source_type": project.source_type,
        "module_count": len(modules),
        "task_count": task_count,
        "members_granted": granted,
    }
