"""OSS v1 schema additions: settings, operator keys, heartbeats, events, webhooks.

Revision ID: 0002_oss_v1
Revises: 0001_baseline
Create Date: 2026-12-13 00:01:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0002_oss_v1"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("workspaces", sa.Column("color", sa.String(length=32), nullable=False, server_default="#64748b"))
    op.add_column("workspaces", sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.false()))

    op.add_column("agents", sa.Column("paused", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("agents", sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("agents", sa.Column("reported_state", sa.String(length=24), nullable=True))
    op.add_column("agents", sa.Column("reported_model", sa.String(length=120), nullable=True))
    op.add_column("agents", sa.Column("token_created_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("agents", sa.Column("token_last_used_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("agents", sa.Column("sort_order", sa.Integer(), nullable=False, server_default="100"))

    op.add_column("issue_threads", sa.Column("status", sa.String(length=24), nullable=False, server_default="active"))

    op.create_table(
        "app_settings",
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("key"),
    )

    op.create_table(
        "operator_keys",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("key_prefix", sa.String(length=16), nullable=False),
        sa.Column("key_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_operator_keys_key_hash", "operator_keys", ["key_hash"], unique=True)

    op.create_table(
        "agent_events",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("agent_id", sa.String(length=64), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("issue_id", sa.String(length=64), nullable=True),
        sa.Column("gate_id", sa.String(length=64), nullable=True),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("acked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["agent_id"], ["agents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["gate_id"], ["gates.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["issue_id"], ["issues.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_agent_events_agent_acked_created", "agent_events", ["agent_id", "acked_at", "created_at"], unique=False)

    op.create_table(
        "webhooks",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("url", sa.String(length=500), nullable=False),
        sa.Column("secret", sa.String(length=128), nullable=False),
        sa.Column("agent_id", sa.String(length=64), nullable=True),
        sa.Column("events_json", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["agent_id"], ["agents.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_webhooks_agent_id", "webhooks", ["agent_id"], unique=False)

    op.create_table(
        "webhook_deliveries",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("webhook_id", sa.String(length=64), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=True),
        sa.Column("ok", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["webhook_id"], ["webhooks.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_webhook_deliveries_webhook_created", "webhook_deliveries", ["webhook_id", "created_at"], unique=False)


def downgrade() -> None:
    op.drop_table("webhook_deliveries")
    op.drop_table("webhooks")
    op.drop_table("agent_events")
    op.drop_table("operator_keys")
    op.drop_table("app_settings")
    with op.batch_alter_table("issue_threads") as batch:
        batch.drop_column("status")
    with op.batch_alter_table("agents") as batch:
        batch.drop_column("sort_order")
        batch.drop_column("token_last_used_at")
        batch.drop_column("token_created_at")
        batch.drop_column("reported_model")
        batch.drop_column("reported_state")
        batch.drop_column("last_seen_at")
        batch.drop_column("paused")
    with op.batch_alter_table("workspaces") as batch:
        batch.drop_column("archived")
        batch.drop_column("color")
