from sqlalchemy import Boolean, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class Alert(Base):
    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    character_id: Mapped[int | None] = mapped_column(ForeignKey("characters.id", ondelete="SET NULL"), nullable=True)
    tipo_alerta: Mapped[str] = mapped_column(String(100), nullable=False)
    nivel: Mapped[str] = mapped_column(String(50), nullable=False, default="info")
    mensagem: Mapped[str] = mapped_column(Text, nullable=False)
    resolvido: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    criado_em: Mapped[str | None] = mapped_column(String(50), nullable=True)
    resolvido_em: Mapped[str | None] = mapped_column(String(50), nullable=True)

    character = relationship("Character", back_populates="alerts")
