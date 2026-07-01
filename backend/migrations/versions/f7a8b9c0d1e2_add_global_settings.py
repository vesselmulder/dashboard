"""add global_settings (RVAs IL2CPP do agente)

Revision ID: f7a8b9c0d1e2
Revises: e1f2a3b4c5d6
Create Date: 2026-06-08 12:00:00.000000

"""
import json
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f7a8b9c0d1e2"
down_revision: Union[str, Sequence[str], None] = "e1f2a3b4c5d6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Seed inicial = RVAs do DEFAULT_CONFIG do agente (build 2026-06-05). É só um
# placeholder: o dono publica os RVAs corretos do build atual pela GUI
# ("Enviar RVAs deste PC") ou pelo CLI (run_agent.py push-rvas), sem reembarcar o .exe.
_SEED_RVAS = {
    "type_info_rvas": {
        "Mega.MLoginUI": 0x054257C0,
        "Mega.Game": 0x0545D388,
    },
    "method_rvas": {
        "UnityEngine.UI.Button.Press": 0x04600150,
        "UnityEngine.Events.UnityEvent.Invoke": 0x04539B80,
    },
}


def upgrade() -> None:
    table = op.create_table(
        "global_settings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("chave", sa.String(length=100), nullable=False),
        sa.Column("valor", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("chave", name="uq_global_settings_chave"),
    )
    op.create_index(op.f("ix_global_settings_id"), "global_settings", ["id"], unique=False)
    op.bulk_insert(
        table,
        [{"chave": "agent_memory_rvas", "valor": json.dumps(_SEED_RVAS)}],
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_global_settings_id"), table_name="global_settings")
    op.drop_table("global_settings")
