from sqlalchemy import ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class StorageProfile(Base):
    __tablename__ = "storage_profiles"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    character_id: Mapped[int] = mapped_column(ForeignKey("characters.id", ondelete="CASCADE"), nullable=False)
    tipo_armazenamento: Mapped[str | None] = mapped_column(String(100), nullable=True)
    categoria_item: Mapped[str | None] = mapped_column(String(100), nullable=True)
    subcategoria_item: Mapped[str | None] = mapped_column(String(100), nullable=True)
    lotacao_estimada: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ultima_movimentacao: Mapped[str | None] = mapped_column(String(50), nullable=True)
    regra_destino: Mapped[str | None] = mapped_column(Text, nullable=True)
    observacoes: Mapped[str | None] = mapped_column(Text, nullable=True)

    character = relationship("Character", back_populates="storage_profiles")
