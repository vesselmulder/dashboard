from sqlalchemy.orm import Session

from app.models.global_setting import GlobalSetting


class GlobalSettingsService:
    """Acesso a configurações globais (sem user_id)."""

    def get_by_key(self, db: Session, key: str) -> GlobalSetting | None:
        return db.query(GlobalSetting).filter(GlobalSetting.chave == key).first()

    def get_value(self, db: Session, key: str) -> str | None:
        item = self.get_by_key(db, key)
        return item.valor if item else None

    def upsert(self, db: Session, key: str, value: str | None) -> GlobalSetting:
        item = self.get_by_key(db, key)
        if item is None:
            item = GlobalSetting(chave=key, valor=value)
            db.add(item)
        else:
            item.valor = value
        db.commit()
        db.refresh(item)
        return item


global_settings_service = GlobalSettingsService()
