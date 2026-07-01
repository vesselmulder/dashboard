from sqlalchemy.orm import Session

from app.models.account import Account
from app.models.character import Character
from app.models.storage_profile import StorageProfile
from app.services.crud_base import CRUDBase


class StorageProfilesService(CRUDBase):
    def __init__(self):
        super().__init__(StorageProfile)

    def _serialize(self, profile: StorageProfile, character: Character, account: Account):
        return {
            "id": profile.id,
            "character_id": character.id,
            "character_nome": character.nome,
            "character_classe": character.classe,
            "account_login": account.login,
            "tipo_armazenamento": profile.tipo_armazenamento,
            "categoria_item": profile.categoria_item,
            "subcategoria_item": profile.subcategoria_item,
            "lotacao_estimada": profile.lotacao_estimada,
            "ultima_movimentacao": profile.ultima_movimentacao,
            "regra_destino": profile.regra_destino,
            "observacoes": profile.observacoes,
        }

    def _query_with_relations(self, db: Session, user_id: int | None = None):
        q = (
            db.query(StorageProfile, Character, Account)
            .join(Character, StorageProfile.character_id == Character.id)
            .join(Account, Character.account_id == Account.id)
        )
        if user_id is not None:
            q = q.filter(Character.user_id == user_id)
        return q

    def get_model(self, db: Session, profile_id: int, user_id: int | None = None):
        q = (
            db.query(StorageProfile)
            .join(Character, StorageProfile.character_id == Character.id)
            .filter(StorageProfile.id == profile_id)
        )
        if user_id is not None:
            q = q.filter(Character.user_id == user_id)
        return q.first()

    def get(self, db: Session, profile_id: int, user_id: int | None = None):
        row = self._query_with_relations(db, user_id).filter(StorageProfile.id == profile_id).first()
        if row is None:
            return None

        profile, character, account = row
        return self._serialize(profile, character, account)

    def get_multi(
        self,
        db: Session,
        skip: int = 0,
        limit: int = 100,
        character_id: int | None = None,
        user_id: int | None = None,
    ):
        query = self._query_with_relations(db, user_id)

        if character_id is not None:
            query = query.filter(StorageProfile.character_id == character_id)

        rows = query.order_by(Character.nome.asc(), StorageProfile.id.asc()).offset(skip).limit(limit).all()
        return [self._serialize(profile, character, account) for profile, character, account in rows]

    def get_by_character_id(self, db: Session, character_id: int, exclude_id: int | None = None):
        query = db.query(StorageProfile).filter(StorageProfile.character_id == character_id)
        if exclude_id is not None:
            query = query.filter(StorageProfile.id != exclude_id)
        return query.first()

    def create(self, db: Session, obj_in: dict):
        payload = {**obj_in}
        payload.setdefault("tipo_armazenamento", "bau")
        created = super().create(db, payload)
        return self.get(db, created.id)

    def update(self, db: Session, db_obj: StorageProfile, obj_in: dict):
        payload = {**obj_in}
        if "tipo_armazenamento" in payload and payload["tipo_armazenamento"] is None:
            payload["tipo_armazenamento"] = "bau"
        updated = super().update(db, db_obj, payload)
        return self.get(db, updated.id)

    def remove(self, db: Session, item_id: int, user_id: int | None = None):
        db_obj = self.get_model(db, item_id, user_id)
        if db_obj is None:
            return None

        payload = self.get(db, item_id)
        db.delete(db_obj)
        db.commit()
        return payload


storage_profiles_service = StorageProfilesService()
