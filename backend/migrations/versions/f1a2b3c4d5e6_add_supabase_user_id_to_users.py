"""add supabase_user_id to users

Revision ID: f1a2b3c4d5e6
Revises: 42c86794ed1c
Create Date: 2026-04-26 00:00:00.000000

Prepares User table for future Supabase Auth migration.
supabase_user_id is nullable — NULL means user still on local auth.
"""

from alembic import op
import sqlalchemy as sa

revision = "f1a2b3c4d5e6"
down_revision = "42c86794ed1c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("supabase_user_id", sa.String(255), nullable=True),
    )
    op.create_index("ix_users_supabase_user_id", "users", ["supabase_user_id"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_users_supabase_user_id", table_name="users")
    op.drop_column("users", "supabase_user_id")
