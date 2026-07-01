from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class Character(Base):
    __tablename__ = "characters"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False, index=True, unique=True
    )
    nome: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    classe: Mapped[str] = mapped_column(String(50), nullable=False)
    resets: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    level: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    master_level: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    ruud: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status_geral: Mapped[str | None] = mapped_column(String(50), nullable=True)
    santa_group: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Última morte conhecida (texto cru do dashboard/snapshot). Usado para distinguir
    # morte real de queda comum: quando muda entre leituras, houve morte. Ver
    # DashboardService._track_status_transition.
    last_known_death_at: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # Marca que uma morte foi detectada e a queda (online 1->0) dela ainda não chegou.
    # Quando a queda chega na leitura seguinte, é classificada como morte (não "caiu sem
    # ser morte"). Ver DashboardService._track_status_transition.
    pending_death_offline: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("0"), default=False
    )
    # Início da janela de confirmação de queda: setado quando o personagem cai
    # (online 1->0) SEM morte vista. Enquanto setado (e dentro de
    # OFFLINE_DEATH_CONFIRM_SECONDS) a classificação queda x morte fica pendente:
    # nem "caiu sem ser morte" é notificado nem o agente reloga. Ver
    # DashboardService._track_status_transition.
    offline_check_since: Mapped[DateTime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    observacoes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[DateTime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"))
    updated_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), onupdate=func.now()
    )

    user = relationship("User", back_populates="characters")
    account = relationship("Account", back_populates="characters")
    category_configs = relationship(
        "CharacterCategoryConfig", back_populates="character", cascade="all, delete-orphan"
    )
    farm_sessions = relationship("FarmSession", back_populates="character", cascade="all, delete-orphan")
    hunt_sessions = relationship("HuntSession", back_populates="character", cascade="all, delete-orphan")
    up_sessions = relationship("UpSession", back_populates="character", cascade="all, delete-orphan")
    storage_profiles = relationship("StorageProfile", back_populates="character", cascade="all, delete-orphan")
    alerts = relationship("Alert", back_populates="character", passive_deletes=True)
