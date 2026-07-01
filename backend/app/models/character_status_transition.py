from datetime import datetime, timezone
from sqlalchemy import Column, DateTime, Integer, String, ForeignKey, Index
from sqlalchemy.orm import relationship

from app.core.database import Base


class CharacterStatusTransition(Base):
    """Rastreia histórico de transições de status para auditoria e detecção de mudanças rápidas."""

    __tablename__ = "character_status_transitions"

    id = Column(Integer, primary_key=True, index=True)
    character_id = Column(Integer, ForeignKey("characters.id"), nullable=False, index=True)
    previous_status = Column(String(100), nullable=True)
    new_status = Column(String(100), nullable=False)
    was_online = Column(Integer, nullable=True)  # 1 or 0
    is_online = Column(Integer, nullable=True)  # 1 or 0
    offline_count_before = Column(Integer, nullable=True)
    offline_count_after = Column(Integer, nullable=True)
    reason = Column(String(255), nullable=True)  # "manual", "offline_count_increase", "polling_update", etc
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    character = relationship("Character")

    __table_args__ = (
        Index("ix_character_status_transitions_character_id_created_at", "character_id", "created_at"),
    )
