"""add agent statuses

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-04-19 18:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e5f6a7b8c9d0"
down_revision: Union[str, Sequence[str], None] = "d4e5f6a7b8c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "agent_statuses",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_config_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("config_account_count", sa.Integer(), nullable=True),
        sa.Column("agent_version", sa.String(length=50), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", name="uq_agent_statuses_user_id"),
    )
    op.create_index(op.f("ix_agent_statuses_id"), "agent_statuses", ["id"], unique=False)
    op.create_index(op.f("ix_agent_statuses_user_id"), "agent_statuses", ["user_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_agent_statuses_user_id"), table_name="agent_statuses")
    op.drop_index(op.f("ix_agent_statuses_id"), table_name="agent_statuses")
    op.drop_table("agent_statuses")
