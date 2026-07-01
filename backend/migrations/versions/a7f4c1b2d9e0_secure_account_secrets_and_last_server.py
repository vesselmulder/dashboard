"""secure account secrets and add last known server

Revision ID: a7f4c1b2d9e0
Revises: 42c86794ed1c
Create Date: 2026-04-18 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "a7f4c1b2d9e0"
down_revision: Union[str, Sequence[str], None] = "42c86794ed1c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("accounts") as batch_op:
        batch_op.add_column(sa.Column("last_known_server", sa.String(length=50), nullable=True))
        batch_op.alter_column("senha", existing_type=sa.String(length=255), type_=sa.Text(), existing_nullable=True)
        batch_op.alter_column(
            "email_recuperacao",
            existing_type=sa.String(length=255),
            type_=sa.Text(),
            existing_nullable=True,
        )
        batch_op.alter_column("key", existing_type=sa.String(length=255), type_=sa.Text(), existing_nullable=True)
        batch_op.alter_column("keym", existing_type=sa.String(length=255), type_=sa.Text(), existing_nullable=True)


def downgrade() -> None:
    with op.batch_alter_table("accounts") as batch_op:
        batch_op.alter_column("keym", existing_type=sa.Text(), type_=sa.String(length=255), existing_nullable=True)
        batch_op.alter_column("key", existing_type=sa.Text(), type_=sa.String(length=255), existing_nullable=True)
        batch_op.alter_column(
            "email_recuperacao",
            existing_type=sa.Text(),
            type_=sa.String(length=255),
            existing_nullable=True,
        )
        batch_op.alter_column("senha", existing_type=sa.Text(), type_=sa.String(length=255), existing_nullable=True)
        batch_op.drop_column("last_known_server")
