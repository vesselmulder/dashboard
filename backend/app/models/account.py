from sqlalchemy import Boolean, DateTime, Float, ForeignKey, String, Text, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        UniqueConstraint("user_id", "login", name="uq_accounts_user_login"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    login: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    senha: Mapped[str | None] = mapped_column(Text, nullable=True)
    email_recuperacao: Mapped[str | None] = mapped_column(Text, nullable=True)
    key: Mapped[str | None] = mapped_column(Text, nullable=True)
    keym: Mapped[str | None] = mapped_column(Text, nullable=True)
    vip_ativo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    vip_expira_em: Mapped[str | None] = mapped_column(String(50), nullable=True)
    last_known_server: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # Bloqueio de relog: setado quando o VIP expira ou o agente reporta sem-VIP.
    # O agente nao reloga contas bloqueadas ate o dono reconfigurar (limpa no update).
    relog_blocked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, server_default=text("0"))
    relog_blocked_reason: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # Último início de relog reportado pelo agente (evento relog_started). Usado para
    # suprimir a notificação "caiu (sem ser morte)" de quedas provocadas pelo próprio
    # relog (RELOG_NOTIFY_SUPPRESS_SECONDS no dashboard_service).
    relog_started_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Override por conta da duracao do offattack (horas). None = usa o padrao do
    # usuario (setting offattack_default_duration_hours) ou 12h.
    offattack_duration_hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    observacoes: Mapped[str | None] = mapped_column(Text, nullable=True)
    tags: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[DateTime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"))
    updated_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), onupdate=func.now()
    )

    user = relationship("User", back_populates="accounts")
    characters = relationship("Character", back_populates="account", cascade="all, delete-orphan")

    @property
    def has_senha(self) -> bool:
        return bool(self.senha)

    @property
    def has_email_recuperacao(self) -> bool:
        return bool(self.email_recuperacao)

    @property
    def has_key(self) -> bool:
        return bool(self.key)

    @property
    def has_keym(self) -> bool:
        return bool(self.keym)
