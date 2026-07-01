import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import DATA_ENCRYPTION_KEY

ENCRYPTED_PREFIX = "enc:v1:"


def _fernet(scope: str | None = None) -> Fernet:
    key_material = DATA_ENCRYPTION_KEY
    if scope:
        key_material = f"{DATA_ENCRYPTION_KEY}:{scope}"
    digest = hashlib.sha256(key_material.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(value: str | None, scope: str | None = None) -> str | None:
    if value is None or value == "":
        return value
    if value.startswith(ENCRYPTED_PREFIX):
        return value
    token = _fernet(scope).encrypt(value.encode("utf-8")).decode("utf-8")
    return f"{ENCRYPTED_PREFIX}{token}"


def decrypt_secret(value: str | None, scope: str | None = None) -> str | None:
    if value is None or value == "":
        return value
    if not value.startswith(ENCRYPTED_PREFIX):
        return value
    token = value[len(ENCRYPTED_PREFIX):]

    try:
        return _fernet(scope).decrypt(token.encode("utf-8")).decode("utf-8")
    except InvalidToken:
        if not scope:
            return None

    try:
        return _fernet().decrypt(token.encode("utf-8")).decode("utf-8")
    except InvalidToken:
        return None


def has_secret(value: str | None, scope: str | None = None) -> bool:
    return bool(decrypt_secret(value, scope))
