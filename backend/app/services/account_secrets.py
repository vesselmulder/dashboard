from app.core.crypto import ENCRYPTED_PREFIX, decrypt_secret, encrypt_secret, has_secret
from app.models.account import Account

SECRET_FIELDS = ("senha", "email_recuperacao", "key", "keym")


def _scope(user_id: int) -> str:
    return f"user:{user_id}"


def encrypt_account_payload(payload: dict, user_id: int) -> dict:
    data = dict(payload)
    for field in SECRET_FIELDS:
        if field in data and data[field] is not None:
            data[field] = encrypt_secret(data[field], _scope(user_id))
    return data


def decrypt_account_secret(account: Account, field: str) -> str | None:
    if field not in SECRET_FIELDS:
        raise ValueError(f"Campo de segredo desconhecido: {field}")
    return decrypt_secret(getattr(account, field), _scope(account.user_id))


def account_has_secret(account: Account, field: str) -> bool:
    if field not in SECRET_FIELDS:
        raise ValueError(f"Campo de segredo desconhecido: {field}")
    return has_secret(getattr(account, field), _scope(account.user_id))


def encrypt_plaintext_account_secrets(account: Account) -> bool:
    changed = False
    for field in SECRET_FIELDS:
        value = getattr(account, field)
        if not value or value.startswith(ENCRYPTED_PREFIX):
            continue
        setattr(account, field, encrypt_secret(value, _scope(account.user_id)))
        changed = True
    return changed
