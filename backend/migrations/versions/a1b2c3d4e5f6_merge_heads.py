"""merge_heads

Revision ID: a1b2c3d4e5f6
Revises: e5f6a7b8c9d0, f1a2b3c4d5e6
Create Date: 2026-04-26 00:00:00.000000

"""
from typing import Sequence, Union

revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, Sequence[str], None] = ("e5f6a7b8c9d0", "f1a2b3c4d5e6")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
