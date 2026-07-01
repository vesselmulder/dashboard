"""add offattack_duration_hours to accounts

Revision ID: b3c5d7e9f1a2
Revises: a7b9c1d2e3f4
Create Date: 2026-06-05

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b3c5d7e9f1a2"
down_revision: Union[str, Sequence[str], None] = "a7b9c1d2e3f4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("accounts") as batch_op:
        batch_op.add_column(sa.Column("offattack_duration_hours", sa.Float(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("accounts") as batch_op:
        batch_op.drop_column("offattack_duration_hours")
