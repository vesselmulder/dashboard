from sqlalchemy.orm import Session

from app.models.category import Category
from app.services.crud_base import CRUDBase


DEFAULT_CATEGORIES = [
    {"nome": "farm", "descricao": "Operacao principal de farm", "cor": "#1F9D55", "ativo": True},
    {"nome": "upando", "descricao": "Personagem em processo de evolucao", "cor": "#D97706", "ativo": True},
    {"nome": "mula_hunt", "descricao": "Apoio logístico para hunt", "cor": "#DC2626", "ativo": True},
    {"nome": "bau", "descricao": "Armazenamento e controle de itens", "cor": "#2563EB", "ativo": True},
    {"nome": "evento", "descricao": "Personagem alocado em eventos", "cor": "#7C3AED", "ativo": True},
    {"nome": "parado", "descricao": "Sem operacao no momento", "cor": "#6B7280", "ativo": True},
    {"nome": "reserva", "descricao": "Disponivel para remanejamento", "cor": "#0F766E", "ativo": True},
]


class CategoriesService(CRUDBase):
    def get(self, db: Session, item_id: int, user_id: int):
        return self.get_owned(db, item_id, user_id)

    def get_multi(self, db: Session, user_id: int, skip: int = 0, limit: int = 100):
        return (
            db.query(Category)
            .filter(Category.user_id == user_id)
            .order_by(Category.nome.asc())
            .offset(skip)
            .limit(limit)
            .all()
        )

    def get_by_name(self, db: Session, nome: str, user_id: int):
        return (
            db.query(Category)
            .filter(Category.nome == nome, Category.user_id == user_id)
            .first()
        )

    def create(self, db: Session, obj_in: dict, user_id: int):
        return self.create_owned(db, obj_in, user_id)

    def remove(self, db: Session, item_id: int, user_id: int):
        return self.remove_owned(db, item_id, user_id)

    def ensure_default_categories(self, db: Session, user_id: int):
        existing_names = {
            item.nome
            for item in db.query(Category).filter(Category.user_id == user_id).all()
        }
        missing = [
            Category(**item, user_id=user_id)
            for item in DEFAULT_CATEGORIES
            if item["nome"] not in existing_names
        ]
        if missing:
            db.add_all(missing)
            db.commit()
        return self.get_multi(db, user_id=user_id, skip=0, limit=100)


categories_service = CategoriesService(Category)
