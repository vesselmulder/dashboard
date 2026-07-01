"""ensure supabase_user_id column exists

Revision ID: b1c2d3e4f5a6
Revises: a1b2c3d4e5f6
Create Date: 2026-04-27 00:00:00.000000

Idempotent fix: the previous migration (f1a2b3c4d5e6) may have been recorded
in alembic_version without actually applying the DDL if the ALTER TABLE was
cancelled by a lock timeout that rolled back inside a savepoint. This migration
uses IF NOT EXISTS to ensure the column and index are always present.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b1c2d3e4f5a6"
down_revision: Union[str, Sequence[str], None] = "a1b2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        bind.execute(sa.text(
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS supabase_user_id VARCHAR(255)"
        ))
        bind.execute(sa.text(
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_users_supabase_user_id"
            " ON users (supabase_user_id)"
        ))
    elif bind.dialect.name == "sqlite":
        result = bind.execute(sa.text("PRAGMA table_info(users)"))
        cols = [row[1] for row in result]
        if "supabase_user_id" not in cols:
            bind.execute(sa.text(
                "ALTER TABLE users ADD COLUMN supabase_user_id VARCHAR(255)"
            ))


def downgrade() -> None:
    pass
