from sqlalchemy import ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class HuntSession(Base):
    __tablename__ = "hunt_sessions"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    character_id: Mapped[int] = mapped_column(ForeignKey("characters.id", ondelete="CASCADE"), nullable=False)
    mapa: Mapped[str | None] = mapped_column(String(100), nullable=True)
    servidor: Mapped[str | None] = mapped_column(String(50), nullable=True)
    rota: Mapped[str | None] = mapped_column(String(100), nullable=True)
    alvo: Mapped[str | None] = mapped_column(String(100), nullable=True)
    produtividade_diaria: Mapped[int | None] = mapped_column(Integer, nullable=True)
    meta_diaria: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ultimo_relog: Mapped[str | None] = mapped_column(String(50), nullable=True)
    risco: Mapped[str | None] = mapped_column(String(100), nullable=True)
    observacoes: Mapped[str | None] = mapped_column(Text, nullable=True)

    character = relationship("Character", back_populates="hunt_sessions")
