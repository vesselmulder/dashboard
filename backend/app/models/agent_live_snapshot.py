from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class AgentLiveSnapshot(Base):
    __tablename__ = "agent_live_snapshots"
    __table_args__ = (
        UniqueConstraint("user_id", "account_id", name="uq_agent_live_snapshots_user_account"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    character_id: Mapped[int | None] = mapped_column(
        ForeignKey("characters.id", ondelete="SET NULL"), nullable=True, index=True
    )
    login: Mapped[str] = mapped_column(String(100), nullable=False, index=True)

    online: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    server: Mapped[str | None] = mapped_column(String(50), nullable=True)
    map_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    map_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    coordinate: Mapped[str | None] = mapped_column(String(50), nullable=True)
    x: Mapped[int | None] = mapped_column(Integer, nullable=True)
    y: Mapped[int | None] = mapped_column(Integer, nullable=True)

    resets: Mapped[int | None] = mapped_column(Integer, nullable=True)
    level: Mapped[int | None] = mapped_column(Integer, nullable=True)
    master_level: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ruud: Mapped[int | None] = mapped_column(Integer, nullable=True)

    guild: Mapped[str | None] = mapped_column(String(255), nullable=True)
    friends: Mapped[str | None] = mapped_column(String(255), nullable=True)
    locked: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    mail_subject: Mapped[str | None] = mapped_column(String(255), nullable=True)
    mail_date: Mapped[str | None] = mapped_column(String(100), nullable=True)
    last_attack_at: Mapped[str | None] = mapped_column(String(100), nullable=True)
    last_attack_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    last_death_at: Mapped[str | None] = mapped_column(String(100), nullable=True)
    last_death_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    statistic_date: Mapped[str | None] = mapped_column(String(100), nullable=True)
    statistic_last_level: Mapped[int | None] = mapped_column(Integer, nullable=True)
    statistic_last_reset: Mapped[int | None] = mapped_column(Integer, nullable=True)
    statistic_mode: Mapped[str | None] = mapped_column(String(100), nullable=True)
    statistic_offline_count: Mapped[int | None] = mapped_column(Integer, nullable=True)

    source: Mapped[str | None] = mapped_column(String(100), nullable=True)
    synced_at: Mapped[DateTime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    created_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP")
    )
    updated_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), onupdate=func.now()
    )
