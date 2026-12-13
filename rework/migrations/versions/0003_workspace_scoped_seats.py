"""Add allowed_workspaces_json to agents for workspace-scoped pool seats.

Revision ID: 0003_workspace_scoped_seats
Revises: 0002_oss_v1
Create Date: 2026-12-13 13:30:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0003_workspace_scoped_seats"
down_revision = "0002_oss_v1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agents", sa.Column("allowed_workspaces_json", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("agents") as batch:
        batch.drop_column("allowed_workspaces_json")
