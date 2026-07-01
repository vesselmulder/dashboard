"""fix refresh sessions sqlite timestamp default

Revision ID: c9d1e2f3a4b5
Revises: b2c8d4e5f6a7
Create Date: 2026-04-19 12:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c9d1e2f3a4b5"
down_revision: Union[str, Sequence[str], None] = "b2c8d4e5f6a7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _create_refresh_sessions_table(default_sql: str) -> None:
    op.create_table(
        "refresh_sessions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("refresh_jti", sa.String(length=128), nullable=False),
        sa.Column("user_agent", sa.String(length=255), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text(default_sql),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )


def _create_refresh_sessions_indexes() -> None:
    op.create_index(op.f("ix_refresh_sessions_id"), "refresh_sessions", ["id"], unique=False)
    op.create_index(op.f("ix_refresh_sessions_user_id"), "refresh_sessions", ["user_id"], unique=False)
    op.create_index(
        op.f("ix_refresh_sessions_refresh_jti"),
        "refresh_sessions",
        ["refresh_jti"],
        unique=True,
    )


def _recreate_sqlite_table(default_sql: str) -> None:
    op.execute("PRAGMA foreign_keys=OFF")
    op.drop_index(op.f("ix_refresh_sessions_refresh_jti"), table_name="refresh_sessions")
    op.drop_index(op.f("ix_refresh_sessions_user_id"), table_name="refresh_sessions")
    op.drop_index(op.f("ix_refresh_sessions_id"), table_name="refresh_sessions")
    op.rename_table("refresh_sessions", "refresh_sessions_old")
    _create_refresh_sessions_table(default_sql)
    op.execute(
        """
        INSERT INTO refresh_sessions (
            id, user_id, refresh_jti, user_agent, created_at, expires_at, revoked_at
        )
        SELECT id, user_id, refresh_jti, user_agent, created_at, expires_at, revoked_at
        FROM refresh_sessions_old
        """
    )
    op.drop_table("refresh_sessions_old")
    _create_refresh_sessions_indexes()
    op.execute("PRAGMA foreign_keys=ON")


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        _recreate_sqlite_table("CURRENT_TIMESTAMP")
        return

    op.alter_column(
        "refresh_sessions",
        "created_at",
        existing_type=sa.DateTime(timezone=True),
        existing_nullable=False,
        server_default=sa.text("CURRENT_TIMESTAMP"),
    )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        _recreate_sqlite_table("now()")
        return

    op.alter_column(
        "refresh_sessions",
        "created_at",
        existing_type=sa.DateTime(timezone=True),
        existing_nullable=False,
        server_default=sa.text("now()"),
    )
