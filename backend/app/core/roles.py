"""The three user roles. One definition used by the API, the CLI and the database check."""

from enum import StrEnum


class Role(StrEnum):
    ADMIN = "admin"
    PROJECT_MANAGER = "project_manager"
    TEAM_LEAD = "team_lead"


ROLE_VALUES: tuple[str, ...] = tuple(role.value for role in Role)
ROLE_PATTERN = "^(" + "|".join(ROLE_VALUES) + ")$"
