from cryptography.fernet import Fernet, InvalidToken
from app.config import settings

_PREFIX = "fernet:v1:"
_PHI_KEYS = {"nationalid", "ssn", "phone", "telecom", "address", "clinicalnotes", "notes", "diagnosis", "diagnoses", "description", "text"}


def _fernet() -> Fernet:
    import base64
    import hashlib
    key = settings.encryption_key
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, TypeError):
        return Fernet(base64.urlsafe_b64encode(hashlib.sha256(key.encode("utf-8")).digest()))


def encrypt_phi(value: str | None) -> str | None:
    if value is None or value.startswith(_PREFIX):
        return value
    return _PREFIX + _fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_phi(value: str | None) -> str | None:
    if value is None:
        return None
    token = value[len(_PREFIX):] if value.startswith(_PREFIX) else value
    # Prior app versions stored Fernet tokens without a prefix. Preserve legacy
    # plaintext rows by only decrypting recognizable Fernet tokens.
    if not token.startswith("gAAAA"):
        return value
    try:
        return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, UnicodeError) as exc:
        if value.startswith(_PREFIX):
            raise ValueError("Unable to decrypt protected health information") from exc
        return value


def transform_phi_fields(value, *, decrypt=False):
    """Recursively transform sensitive FHIR JSON fields without altering structure."""
    if isinstance(value, dict):
        transformed = {}
        for key, item in value.items():
            normalized = "".join(ch for ch in key.lower() if ch.isalnum())
            if normalized in _PHI_KEYS and isinstance(item, str):
                transformed[key] = decrypt_phi(item) if decrypt else encrypt_phi(item)
            else:
                transformed[key] = transform_phi_fields(item, decrypt=decrypt)
        return transformed
    if isinstance(value, list):
        return [transform_phi_fields(item, decrypt=decrypt) for item in value]
    return value
