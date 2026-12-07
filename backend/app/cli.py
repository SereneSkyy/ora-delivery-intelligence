"""Command-line helpers. Run these from the backend folder, or in Docker with
`docker compose exec api ...` (the API's restricted account; model files live in this
container) or `docker compose run --rm migrate ...` (the database owner):

python -m app.cli bootstrap-demo                 # users + demo project + trained model, one step
python -m app.cli create-user --email you@example.com --name "Your Name" --role admin
python -m app.cli seed-demo-users
python -m app.cli reset-password --email you@example.com   # prints a new password once
python -m app.cli demo-project --name "Django Demo" --grant-all
python -m app.cli import-git --name Django --path django --months 36
python -m app.cli import-tasks --project Django --file data/tasks.csv
python -m app.cli train --project "Django Demo"
python -m app.cli delete-project --name Django --confirm Django   # permanent
python -m app.cli check-alerts                   # schedule this to send alerts
python -m app.cli purge-expired                  # schedule this (runs as the database owner)
python -m app.cli provision-db-role              # run once per deploy, as the database owner
"""

import argparse
import getpass
import os
import secrets
import sys
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.roles import ROLE_VALUES, Role
from app.core.security import hash_password
from app.db.models import Project, User
from app.db.session import SessionLocal

MIN_PASSWORD_LENGTH = 12

DEMO_USERS = [
    ("admin@example.com", "Demo Administrator", Role.ADMIN),
    ("pm@example.com", "Demo Project Manager", Role.PROJECT_MANAGER),
    ("lead@example.com", "Demo Team Lead", Role.TEAM_LEAD),
]


def add_user(db: Session, email: str, name: str, role: str, password: str) -> bool:
    """Create a user. Returns False if the e-mail already exists."""
    email = email.strip().lower()
    if db.scalar(select(User).where(User.email == email)) is not None:
        return False
    db.add(User(email=email, full_name=name, role=role, password_hash=hash_password(password)))
    db.commit()
    return True


def _project_by_name(db: Session, name: str) -> Project | None:
    return db.scalar(select(Project).where(Project.name == name))


def create_user(args: argparse.Namespace) -> int:
    if "@" not in args.email:
        print("That does not look like an e-mail address.")
        return 1
    if args.password_env:
        # For automation (CI, scripted setup): the password never appears on the command line.
        password = os.environ.get(args.password_env, "")
    else:
        password = getpass.getpass("Password (at least 12 characters): ")
        if password != getpass.getpass("Repeat password: "):
            print("Passwords do not match.")
            return 1
    if len(password) < MIN_PASSWORD_LENGTH:
        print("Password is too short.")
        return 1
    with SessionLocal() as db:
        created = add_user(db, args.email, args.name, args.role, password)
    print("User created." if created else "A user with that e-mail already exists.")
    return 0


def reset_password(args: argparse.Namespace) -> int:
    """Set a new password, unlock the account and sign it out everywhere."""
    from sqlalchemy import update

    from app.core.timeutils import utcnow
    from app.db.models import RefreshToken

    if args.password_env:
        password = os.environ.get(args.password_env, "")
        if len(password) < MIN_PASSWORD_LENGTH:
            print(f"{args.password_env} must hold at least {MIN_PASSWORD_LENGTH} characters.")
            return 1
    else:
        password = secrets.token_urlsafe(12)
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == args.email.strip().lower()))
        if user is None:
            print("No account with that e-mail address.")
            return 1
        user.password_hash = hash_password(password)
        user.failed_login_count = 0
        user.locked_until = None
        db.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=utcnow())
        )
        db.commit()
    if args.password_env:
        print(f"Password for {args.email} changed; all its sessions were signed out.")
    else:
        print(f"New password for {args.email} (shown ONCE, copy it now): {password}")
    return 0


def remove_project(args: argparse.Namespace) -> int:
    """Permanently delete a project. The name must be typed twice, exactly."""
    from app.services.audit import write_audit
    from app.services.projects import delete_project

    if args.confirm != args.name:
        print("Not deleted: --confirm must repeat the project name exactly.")
        return 1
    with SessionLocal() as db:
        project = _project_by_name(db, args.name)
        if project is None:
            print(f"No project named '{args.name}'.")
            return 1
        project_id = str(project.id)
        result = delete_project(db, project)
        write_audit(
            db,
            action="project_deleted",
            target_type="project",
            target_id=project_id,
            details={"name": args.name, "via": "cli", **result},
        )
        db.commit()
    print(
        f"Deleted '{args.name}': {result['commits']} commits, {result['tasks']} tasks, "
        f"{result['model_files_removed']} model file(s). Recorded in the audit log."
    )
    return 0


def seed_demo_users(args: argparse.Namespace | None = None) -> int:
    shared = ""
    env_name = getattr(args, "password_env", None)
    if env_name:
        # Automation (CI browser tests): one known password, never printed.
        shared = os.environ.get(env_name, "")
        if len(shared) < MIN_PASSWORD_LENGTH:
            print(f"{env_name} must hold a password of at least {MIN_PASSWORD_LENGTH} characters.")
            return 1
        print("Demo users (password taken from the environment):")
    else:
        print("Demo users (passwords are shown ONCE, so copy them now):")
    with SessionLocal() as db:
        for email, name, role in DEMO_USERS:
            password = shared or secrets.token_urlsafe(12)
            if add_user(db, email, name, role, password):
                print(f"  {role:16} {email:22} {'(from environment)' if shared else password}")
            else:
                print(f"  {role:16} {email:22} (already exists, unchanged)")
    return 0


def demo_project(args: argparse.Namespace) -> int:
    from app.services.demo import create_demo_project

    with SessionLocal() as db:
        if _project_by_name(db, args.name):
            print("A project with that name already exists.")
            return 1
        result = create_demo_project(
            db, name=args.name, task_count=args.tasks, grant_access_to_all=args.grant_all
        )
        db.commit()
    print(
        f"Created '{result['name']}' with {result['module_count']} modules; "
        f"{result['members_granted']} people given access."
    )
    return 0


def import_git(args: argparse.Namespace) -> int:
    from app.core.config import get_settings
    from app.ingestion.git_import import GitImportError
    from app.services.importer import import_git_project
    from app.services.projects import RepoPathError, resolve_repo_path

    try:
        repo = resolve_repo_path(args.path)
    except RepoPathError as exc:
        print(exc)
        return 1
    with SessionLocal() as db:
        if _project_by_name(db, args.name):
            print("A project with that name already exists.")
            return 1
        try:
            result = import_git_project(
                db,
                name=args.name,
                repo=repo,
                months=args.months,
                pseudonym_key=get_settings().pseudonym_key,
                grant_access_to_all=args.grant_all,
            )
            db.commit()
        except GitImportError as exc:
            db.rollback()
            print(f"Import failed: {exc}")
            return 1
    print(
        f"Imported {result['commits_imported']} commits, {result['modules_found']} modules, "
        f"{result['contributors_pseudonymized']} contributor codes; "
        f"{result['rejected_records']} records rejected."
    )
    return 0


def import_task_file(args: argparse.Namespace) -> int:
    from app.ingestion.task_import import TaskFileError
    from app.services.tasks import import_tasks

    path = Path(args.file)
    if not path.is_file():
        print(f"File not found: {path}")
        return 1
    with SessionLocal() as db:
        project = _project_by_name(db, args.project)
        if project is None:
            print("Project not found.")
            return 1
        if project.source_type == "demo":
            print("Real tasks cannot be mixed into a demonstration project.")
            return 1
        try:
            result = import_tasks(db, project.id, path.read_text(encoding="utf-8-sig"))
        except TaskFileError as exc:
            db.rollback()
            print(f"Import failed: {exc}")
            return 1
        db.commit()
    print(
        f"{result['created']} task(s) created, {result['updated']} updated, "
        f"{result['rejected']} rejected."
    )
    for reason, count in sorted(result["rejected_reasons"].items()):
        print(f"  {count:5}  {reason}")
    return 0


def train(args: argparse.Namespace) -> int:
    from app.ml.modeling import train_project

    with SessionLocal() as db:
        project = _project_by_name(db, args.project)
        if project is None:
            print("Project not found.")
            return 1
        try:
            result = train_project(db, project.id)
        except ValueError as exc:
            print(f"Not trained: {exc}")
            return 1
    print(f"Held-out results on {result['sample_count']} later tasks (model / rules / baseline):")
    for name in ("precision", "recall", "f1", "roc_auc", "brier", "effort_mae_hours"):
        values = [str(result[block][name]) for block in ("model", "rules", "baseline")]
        print(f"  {name:18} " + "  /  ".join(values))
    if result.get("rolling_origin"):
        auc = result["rolling_origin"]["model_roc_auc"]
        print(f"  rolling-origin ROC-AUC  {auc['mean']} +/- {auc['sd']}")
    decision = result["decision"]
    print(("Model IN USE: " if decision["use_model"] else "Model NOT used: ") + decision["reason"])
    return 0


def check_alerts(_: argparse.Namespace) -> int:
    from app.services.alerts import AlertDeliveryError, check_and_send_alerts

    with SessionLocal() as db:
        try:
            result = check_and_send_alerts(db)
        except AlertDeliveryError as exc:
            print(str(exc))
            return 1
    print(f"{result['new_alerts']} new alert(s), {result['emails_sent']} e-mail(s) sent.")
    return 0


def purge(_: argparse.Namespace) -> int:
    from app.services.maintenance import purge_expired

    with SessionLocal() as db:
        result = purge_expired(db)
    print(f"Deleted {result['refresh_tokens_deleted']} old sign-in token(s).")
    if result["audit_entries_deleted"] is None:
        print(
            "Audit entries were kept: this database account may only add to the audit log. "
            "Run purge-expired as the database owner, e.g. "
            "`docker compose run --rm migrate python -m app.cli purge-expired`."
        )
        return 2
    print(f"Deleted {result['audit_entries_deleted']} audit entr(y/ies) past retention.")
    return 0


def provision_db_role(_: argparse.Namespace) -> int:
    from app.core.config import get_settings
    from app.db.session import engine
    from app.services.maintenance import provision_app_role

    settings = get_settings()
    if not settings.app_db_password:
        print("APP_DB_PASSWORD is not set; skipping (the API keeps using the owner account).")
        return 0
    try:
        provision_app_role(engine, user=settings.app_db_user, password=settings.app_db_password)
    except (RuntimeError, ValueError) as exc:
        print(f"Not provisioned: {exc}")
        return 1
    print(f"Database role '{settings.app_db_user}' is ready (row access only, no schema changes).")
    return 0


def bootstrap_demo(args: argparse.Namespace) -> int:
    """Everything a first demo needs, in one command. Safe to run again."""
    if seed_demo_users(args):
        return 1
    with SessionLocal() as db:
        exists = _project_by_name(db, args.name) is not None
    if exists:
        print(f"Project '{args.name}' already exists; leaving it unchanged.")
    else:
        status = demo_project(argparse.Namespace(name=args.name, tasks=args.tasks, grant_all=True))
        if status:
            return status
    return train(argparse.Namespace(project=args.name))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Ora Delivery Intelligence helpers")
    sub = parser.add_subparsers(dest="command", required=True)

    boot = sub.add_parser("bootstrap-demo", help="demo users, demo project and a trained model")
    boot.add_argument("--name", default="Django Demo")
    boot.add_argument("--tasks", type=int, default=400)
    boot.add_argument(
        "--password-env", help="give all demo users the password in this environment variable"
    )
    boot.set_defaults(func=bootstrap_demo)

    create = sub.add_parser("create-user", help="create one user")
    create.add_argument("--email", required=True)
    create.add_argument("--name", required=True)
    create.add_argument("--role", required=True, choices=ROLE_VALUES)
    create.add_argument(
        "--password-env", help="read the password from this environment variable (automation)"
    )
    create.set_defaults(func=create_user)

    reset = sub.add_parser(
        "reset-password", help="give an account a new password and sign it out everywhere"
    )
    reset.add_argument("--email", required=True)
    reset.add_argument(
        "--password-env",
        help="use the password in this environment variable instead of a random one",
    )
    reset.set_defaults(func=reset_password)

    rm = sub.add_parser("delete-project", help="permanently delete a project and all its data")
    rm.add_argument("--name", required=True)
    rm.add_argument("--confirm", required=True, help="repeat the project name to confirm")
    rm.set_defaults(func=remove_project)

    seed = sub.add_parser("seed-demo-users", help="create one demo user for each role")
    seed.set_defaults(func=seed_demo_users)

    grant_help = "give every project manager and team lead access (default: nobody)"
    demo = sub.add_parser("demo-project", help="create the synthetic demonstration project")
    demo.add_argument("--name", default="Django Demo")
    demo.add_argument("--tasks", type=int, default=400)
    demo.add_argument("--grant-all", action="store_true", help=grant_help)
    demo.set_defaults(func=demo_project)

    imp = sub.add_parser("import-git", help="import commit metadata from data/repos/<folder>")
    imp.add_argument("--name", required=True)
    imp.add_argument("--path", required=True)
    imp.add_argument("--months", type=int, default=36)
    imp.add_argument("--grant-all", action="store_true", help=grant_help)
    imp.set_defaults(func=import_git)

    tasks = sub.add_parser("import-tasks", help="create/update tasks from a CSV export")
    tasks.add_argument("--project", required=True)
    tasks.add_argument("--file", required=True)
    tasks.set_defaults(func=import_task_file)

    tr = sub.add_parser("train", help="train delay and effort models for a project")
    tr.add_argument("--project", required=True)
    tr.set_defaults(func=train)

    al = sub.add_parser("check-alerts", help="send alerts for new high-risk tasks")
    al.set_defaults(func=check_alerts)

    pu = sub.add_parser("purge-expired", help="delete old sign-in tokens and audit entries")
    pu.set_defaults(func=purge)

    role = sub.add_parser("provision-db-role", help="create the API's least-privilege DB role")
    role.set_defaults(func=provision_db_role)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
