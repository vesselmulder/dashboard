"""add pending_death_offline to characters

Revision ID: e1f2a3b4c5d6
Revises: b3c5d7e9f1a2
Create Date: 2026-06-06 22:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e1f2a3b4c5d6"
down_revision: Union[str, Sequence[str], None] = "b3c5d7e9f1a2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("characters") as batch_op:
        batch_op.add_column(
            sa.Column(
                "pending_death_offline",
                sa.Boolean(),
                nullable=False,
                # sa.false() renderiza por dialeto: "false" no PostgreSQL e "0" no
                # SQLite. (text("0") quebra no Postgres: boolean x integer.)
                server_default=sa.false(),
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("characters") as batch_op:
        batch_op.drop_column("pending_death_offline")
