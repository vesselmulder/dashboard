from sqlalchemy.orm import Session

from app.models.character import Character
from app.models.character_category_config import CharacterCategoryConfig
from app.services.crud_base import CRUDBase


class CharacterCategoryConfigService(CRUDBase):
    def get(self, db: Session, config_id: int, user_id: int | None = None):
        q = (
            db.query(CharacterCategoryConfig)
            .join(Character, CharacterCategoryConfig.character_id == Character.id)
            .filter(CharacterCategoryConfig.id == config_id)
        )
        if user_id is not None:
            q = q.filter(Character.user_id == user_id)
        return q.first()

    def get_multi(
        self,
        db: Session,
        skip: int = 0,
        limit: int = 100,
        character_id: int | None = None,
        user_id: int | None = None,
    ):
        query = (
            db.query(CharacterCategoryConfig)
            .join(Character, CharacterCategoryConfig.character_id == Character.id)
        )
        if user_id is not None:
            query = query.filter(Character.user_id == user_id)
        if character_id is not None:
            query = query.filter(CharacterCategoryConfig.character_id == character_id)
        return query.order_by(CharacterCategoryConfig.prioridade.asc(), CharacterCategoryConfig.id.asc()).offset(
            skip
        ).limit(limit).all()

    def get_by_character_and_category(
        self,
        db: Session,
        character_id: int,
        category_id: int,
        exclude_id: int | None = None,
    ):
        query = db.query(CharacterCategoryConfig).filter(
            CharacterCategoryConfig.character_id == character_id,
            CharacterCategoryConfig.category_id == category_id,
        )
        if exclude_id is not None:
            query = query.filter(CharacterCategoryConfig.id != exclude_id)
        return query.first()

    def remove(self, db: Session, config_id: int, user_id: int | None = None):
        # Verifica propriedade via join com Character antes de deletar.
        db_obj = self.get(db, config_id, user_id)
        if db_obj is None:
            return None
        db.delete(db_obj)
        db.commit()
        return db_obj


character_category_config_service = CharacterCategoryConfigService(CharacterCategoryConfig)
