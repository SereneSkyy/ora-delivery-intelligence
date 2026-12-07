"""task due dates and remaining estimates

Revision ID: a7c2e9d14f30
Revises: f1a7c3d9b210
Create Date: 2026-12-07 18:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a7c2e9d14f30"
down_revision: str | None = "f1a7c3d9b210"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("due_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("tasks", sa.Column("remaining_hours", sa.Numeric(8, 2), nullable=True))


def downgrade() -> None:
    op.drop_column("tasks", "remaining_hours")
    op.drop_column("tasks", "due_at")
