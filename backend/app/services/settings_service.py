from sqlalchemy.orm import Session

from app.models.setting import Setting
from app.services.crud_base import CRUDBase


class SettingsService(CRUDBase):
    def __init__(self):
        super().__init__(Setting)

    def get_multi(self, db: Session, user_id: int, skip: int = 0, limit: int = 100):
        return (
            db.query(Setting)
            .filter(Setting.user_id == user_id)
            .order_by(Setting.chave.asc())
            .offset(skip)
            .limit(limit)
            .all()
        )

    def get_by_key(self, db: Session, key: str, user_id: int):
        return (
            db.query(Setting)
            .filter(Setting.chave == key, Setting.user_id == user_id)
            .first()
        )

    def upsert(self, db: Session, key: str, value: str | None, user_id: int):
        item = self.get_by_key(db, key, user_id)
        if item is None:
            return self.create_owned(db, {"chave": key, "valor": value}, user_id)
        return self.update(db, item, {"valor": value})

    def bulk_upsert(self, db: Session, entries: dict[str, str | None], user_id: int):
        updated_items = [self.upsert(db, key, value, user_id) for key, value in entries.items()]
        return sorted(updated_items, key=lambda item: item.chave)


settings_service = SettingsService()
