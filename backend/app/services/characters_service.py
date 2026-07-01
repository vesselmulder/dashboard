from sqlalchemy.orm import Session

from app.models.character import Character
from app.services.crud_base import CRUDBase


class CharactersService(CRUDBase):
    def get(self, db: Session, item_id: int, user_id: int):
        return self.get_owned(db, item_id, user_id)

    def get_by_account_id(self, db: Session, account_id: int, user_id: int):
        return (
            db.query(Character)
            .filter(Character.account_id == account_id, Character.user_id == user_id)
            .first()
        )

    def get_multi(
        self,
        db: Session,
        user_id: int,
        skip: int = 0,
        limit: int = 100,
        account_id: int | None = None,
        classe: str | None = None,
        status_geral: str | None = None,
    ):
        query = db.query(Character).filter(Character.user_id == user_id)
        if account_id is not None:
            query = query.filter(Character.account_id == account_id)
        if classe:
            query = query.filter(Character.classe == classe)
        if status_geral:
            query = query.filter(Character.status_geral == status_geral)
        return query.order_by(Character.nome.asc()).offset(skip).limit(limit).all()

    def create(self, db: Session, obj_in: dict, user_id: int):
        return self.create_owned(db, obj_in, user_id)

    def remove(self, db: Session, item_id: int, user_id: int):
        return self.remove_owned(db, item_id, user_id)


characters_service = CharactersService(Character)
