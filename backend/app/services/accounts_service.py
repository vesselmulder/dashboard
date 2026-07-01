from sqlalchemy.orm import Session

from app.models.account import Account
from app.services.account_secrets import encrypt_account_payload, encrypt_plaintext_account_secrets
from app.services.crud_base import CRUDBase


class AccountsService(CRUDBase):
    def get(self, db: Session, item_id: int, user_id: int):
        account = self.get_owned(db, item_id, user_id)
        if account and encrypt_plaintext_account_secrets(account):
            db.add(account)
            db.commit()
            db.refresh(account)
        return account

    def get_multi(self, db: Session, user_id: int, skip: int = 0, limit: int = 100):
        accounts = (
            db.query(Account)
            .filter(Account.user_id == user_id)
            .order_by(Account.login.asc())
            .offset(skip)
            .limit(limit)
            .all()
        )
        changed = False
        for account in accounts:
            changed = encrypt_plaintext_account_secrets(account) or changed

        if changed:
            db.commit()
            for account in accounts:
                db.refresh(account)
        return accounts

    def get_by_login(self, db: Session, login: str, user_id: int):
        return (
            db.query(Account)
            .filter(Account.login == login, Account.user_id == user_id)
            .first()
        )

    def create(self, db: Session, obj_in: dict, user_id: int):
        return self.create_owned(db, encrypt_account_payload(obj_in, user_id), user_id)

    def update(self, db: Session, db_obj: Account, obj_in: dict):
        # Reconfigurar VIP (ou qualquer edicao de VIP) limpa o bloqueio de relog,
        # voltando a conta para a fila do agente.
        if "vip_ativo" in obj_in or "vip_expira_em" in obj_in:
            obj_in = {**obj_in, "relog_blocked": False, "relog_blocked_reason": None}
        return super().update(db, db_obj, encrypt_account_payload(obj_in, db_obj.user_id))

    def remove(self, db: Session, item_id: int, user_id: int):
        return self.remove_owned(db, item_id, user_id)


accounts_service = AccountsService(Account)
