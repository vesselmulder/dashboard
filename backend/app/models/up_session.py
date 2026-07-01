from sqlalchemy import ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class UpSession(Base):
    __tablename__ = "up_sessions"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    character_id: Mapped[int] = mapped_column(ForeignKey("characters.id", ondelete="CASCADE"), nullable=False)
    meta_resets: Mapped[int | None] = mapped_column(Integer, nullable=True)
    meta_level: Mapped[int | None] = mapped_column(Integer, nullable=True)
    meta_master_level: Mapped[int | None] = mapped_column(Integer, nullable=True)
    meta_ruud: Mapped[int | None] = mapped_column(Integer, nullable=True)
    etapa: Mapped[str | None] = mapped_column(String(100), nullable=True)
    mapa_ideal: Mapped[str | None] = mapped_column(String(100), nullable=True)
    prioridade: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    suporte_necessario: Mapped[str | None] = mapped_column(String(100), nullable=True)
    ultimo_relog: Mapped[str | None] = mapped_column(String(50), nullable=True)
    observacoes: Mapped[str | None] = mapped_column(Text, nullable=True)

    character = relationship("Character", back_populates="up_sessions")
