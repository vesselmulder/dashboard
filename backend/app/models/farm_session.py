from sqlalchemy import ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class FarmSession(Base):
    __tablename__ = "farm_sessions"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    character_id: Mapped[int] = mapped_column(ForeignKey("characters.id", ondelete="CASCADE"), nullable=False)
    mapa: Mapped[str | None] = mapped_column(String(100), nullable=True)
    servidor: Mapped[str | None] = mapped_column(String(50), nullable=True)
    spot: Mapped[str | None] = mapped_column(String(100), nullable=True)
    coordenada_x: Mapped[int | None] = mapped_column(Integer, nullable=True)
    coordenada_y: Mapped[int | None] = mapped_column(Integer, nullable=True)
    objetivo: Mapped[str | None] = mapped_column(String(100), nullable=True)
    loot_principal: Mapped[str | None] = mapped_column(String(100), nullable=True)
    ultimo_relog: Mapped[str | None] = mapped_column(String(50), nullable=True)
    proximo_relog: Mapped[str | None] = mapped_column(String(50), nullable=True)
    eficiencia_esperada: Mapped[str | None] = mapped_column(String(50), nullable=True)
    prioridade: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    observacoes: Mapped[str | None] = mapped_column(Text, nullable=True)

    character = relationship("Character", back_populates="farm_sessions")
