from typing import Any

from sqlalchemy.orm import Session


class CRUDBase:
    def __init__(self, model):
        self.model = model

    # ------------------------------------------------------------------ #
    # Métodos sem escopo de usuário (modelos sem user_id direto)          #
    # ------------------------------------------------------------------ #

    def get(self, db: Session, item_id: int):
        return db.get(self.model, item_id)

    def get_multi(self, db: Session, skip: int = 0, limit: int = 100):
        return db.query(self.model).offset(skip).limit(limit).all()

    def create(self, db: Session, obj_in: dict[str, Any]):
        db_obj = self.model(**obj_in)
        db.add(db_obj)
        db.commit()
        db.refresh(db_obj)
        return db_obj

    def update(self, db: Session, db_obj, obj_in: dict[str, Any]):
        for field, value in obj_in.items():
            setattr(db_obj, field, value)
        db.add(db_obj)
        db.commit()
        db.refresh(db_obj)
        return db_obj

    def remove(self, db: Session, item_id: int):
        db_obj = self.get(db, item_id)
        if db_obj is None:
            return None
        db.delete(db_obj)
        db.commit()
        return db_obj

    # ------------------------------------------------------------------ #
    # Métodos com escopo de usuário (modelos com user_id direto)          #
    # ------------------------------------------------------------------ #

    def get_owned(self, db: Session, item_id: int, user_id: int):
        return (
            db.query(self.model)
            .filter(self.model.id == item_id, self.model.user_id == user_id)
            .first()
        )

    def get_multi_owned(self, db: Session, user_id: int, skip: int = 0, limit: int = 100):
        return (
            db.query(self.model)
            .filter(self.model.user_id == user_id)
            .offset(skip)
            .limit(limit)
            .all()
        )

    def create_owned(self, db: Session, obj_in: dict[str, Any], user_id: int):
        db_obj = self.model(**obj_in, user_id=user_id)
        db.add(db_obj)
        db.commit()
        db.refresh(db_obj)
        return db_obj

    def remove_owned(self, db: Session, item_id: int, user_id: int):
        db_obj = self.get_owned(db, item_id, user_id)
        if db_obj is None:
            return None
        db.delete(db_obj)
        db.commit()
        return db_obj
