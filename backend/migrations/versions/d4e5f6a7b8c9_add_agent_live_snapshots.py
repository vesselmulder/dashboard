"""add agent live snapshots

Revision ID: d4e5f6a7b8c9
Revises: c9d1e2f3a4b5
Create Date: 2026-04-19 15:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, Sequence[str], None] = "c9d1e2f3a4b5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "agent_live_snapshots",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("character_id", sa.Integer(), nullable=True),
        sa.Column("login", sa.String(length=100), nullable=False),
        sa.Column("online", sa.Boolean(), nullable=True),
        sa.Column("server", sa.String(length=50), nullable=True),
        sa.Column("map_id", sa.String(length=50), nullable=True),
        sa.Column("map_name", sa.String(length=100), nullable=True),
        sa.Column("coordinate", sa.String(length=50), nullable=True),
        sa.Column("x", sa.Integer(), nullable=True),
        sa.Column("y", sa.Integer(), nullable=True),
        sa.Column("resets", sa.Integer(), nullable=True),
        sa.Column("level", sa.Integer(), nullable=True),
        sa.Column("master_level", sa.Integer(), nullable=True),
        sa.Column("ruud", sa.Integer(), nullable=True),
        sa.Column("guild", sa.String(length=255), nullable=True),
        sa.Column("friends", sa.String(length=255), nullable=True),
        sa.Column("locked", sa.Boolean(), nullable=True),
        sa.Column("mail_subject", sa.String(length=255), nullable=True),
        sa.Column("mail_date", sa.String(length=100), nullable=True),
        sa.Column("last_attack_at", sa.String(length=100), nullable=True),
        sa.Column("last_attack_by", sa.String(length=100), nullable=True),
        sa.Column("last_death_at", sa.String(length=100), nullable=True),
        sa.Column("last_death_by", sa.String(length=100), nullable=True),
        sa.Column("statistic_date", sa.String(length=100), nullable=True),
        sa.Column("statistic_last_level", sa.Integer(), nullable=True),
        sa.Column("statistic_last_reset", sa.Integer(), nullable=True),
        sa.Column("statistic_mode", sa.String(length=100), nullable=True),
        sa.Column("statistic_offline_count", sa.Integer(), nullable=True),
        sa.Column("source", sa.String(length=100), nullable=True),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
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
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["character_id"], ["characters.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "account_id", name="uq_agent_live_snapshots_user_account"),
    )
    op.create_index(op.f("ix_agent_live_snapshots_id"), "agent_live_snapshots", ["id"], unique=False)
    op.create_index(op.f("ix_agent_live_snapshots_user_id"), "agent_live_snapshots", ["user_id"], unique=False)
    op.create_index(op.f("ix_agent_live_snapshots_account_id"), "agent_live_snapshots", ["account_id"], unique=False)
    op.create_index(op.f("ix_agent_live_snapshots_character_id"), "agent_live_snapshots", ["character_id"], unique=False)
    op.create_index(op.f("ix_agent_live_snapshots_login"), "agent_live_snapshots", ["login"], unique=False)
    op.create_index(op.f("ix_agent_live_snapshots_synced_at"), "agent_live_snapshots", ["synced_at"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_agent_live_snapshots_synced_at"), table_name="agent_live_snapshots")
    op.drop_index(op.f("ix_agent_live_snapshots_login"), table_name="agent_live_snapshots")
    op.drop_index(op.f("ix_agent_live_snapshots_character_id"), table_name="agent_live_snapshots")
    op.drop_index(op.f("ix_agent_live_snapshots_account_id"), table_name="agent_live_snapshots")
    op.drop_index(op.f("ix_agent_live_snapshots_user_id"), table_name="agent_live_snapshots")
    op.drop_index(op.f("ix_agent_live_snapshots_id"), table_name="agent_live_snapshots")
    op.drop_table("agent_live_snapshots")
