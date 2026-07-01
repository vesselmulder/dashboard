from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class OffAttackSession(Base):
    __tablename__ = "offattack_sessions"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    duration_hours: Mapped[float] = mapped_column(Float, default=12.0, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False)
    last_known_death_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_server: Mapped[str | None] = mapped_column(String(100), nullable=True)
    ended_at: Mapped[str | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[str] = mapped_column(
        DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False
    )

    account = relationship("Account")
