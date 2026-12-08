from cryptography.fernet import Fernet, InvalidToken
from app.config import settings


def _fernet() -> Fernet:
    key = settings.encryption_key
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, TypeError):
        # Accept 32-byte deployment keys and derive a Fernet-compatible key.
        import base64
        import hashlib
        derived = hashlib.sha256(key.encode("utf-8")).digest()
        return Fernet(base64.urlsafe_b64encode(derived))


def encrypt_phi(value: str | None) -> str | None:
    if value is None:
        return None
    return _fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_phi(value: str | None) -> str | None:
    if value is None:
        return None
    try:
        return _fernet().decrypt(value.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, UnicodeError) as exc:
        raise ValueError("Unable to decrypt protected health information") from exc
