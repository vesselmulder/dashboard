from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class GlobalSetting(Base):
    """Configuração GLOBAL (não escopada por usuário).

    Usada para valores que são iguais para todos os tenants — ex.: os RVAs IL2CPP
    do build atual do MEGAMU (chave `agent_memory_rvas`), servidos ao agente por
    `GET /agent/runtime-config` e editáveis pelo admin.
    """

    __tablename__ = "global_settings"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    chave: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    valor: Mapped[str | None] = mapped_column(Text, nullable=True)
