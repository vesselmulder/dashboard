"""Login por código: adiciona login_name, email nullable, remove supabase_user_id

Revision ID: f6e5d4c3b2a1
Revises: c7d8e9f0a1b2
Create Date: 2026-06-02

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "f6e5d4c3b2a1"
down_revision = "c7d8e9f0a1b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    cols = {c["name"] for c in insp.get_columns("users")}
    idx = {i["name"] for i in insp.get_indexes("users")}

    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("login_name", sa.String(length=255), nullable=True))
        batch.alter_column("email", existing_type=sa.String(length=255), nullable=True)
        # Remove o índice antes da coluna (SQLite recria a tabela e tentaria
        # recriar o índice de uma coluna que deixou de existir).
        if "ix_users_supabase_user_id" in idx:
            batch.drop_index("ix_users_supabase_user_id")
        if "supabase_user_id" in cols:
            batch.drop_column("supabase_user_id")
        batch.create_index("ix_users_login_name", ["login_name"], unique=True)


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_index("ix_users_login_name")
        batch.add_column(sa.Column("supabase_user_id", sa.String(length=255), nullable=True))
        batch.create_index("ix_users_supabase_user_id", ["supabase_user_id"], unique=True)
        batch.alter_column("email", existing_type=sa.String(length=255), nullable=False)
        batch.drop_column("login_name")
