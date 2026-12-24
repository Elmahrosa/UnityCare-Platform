from cryptography.fernet import Fernet, InvalidToken

from app.config import settings

_PREFIX = "fernet:v1:"
# Field names whose value is protected health information. Matched on the
# normalized key (lower case, alphanumerics only), so "birthDate" matches
# "birthdate" and "nationalId" matches "nationalid".
_PHI_KEYS = {
    "nationalid", "ssn", "phone", "telecom", "email", "address",
    "clinicalnotes", "notes", "diagnosis", "diagnoses", "description", "text",
    "name", "family", "given", "birthdate", "line", "city", "postalcode",
}
# FHIR nests the sensitive string one level down for these keys, so the child
# field "value" is protected only when its parent key is one of them.
_PHI_VALUE_PARENTS = {"telecom", "identifier", "contact", "address"}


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
    token = value.removeprefix(_PREFIX)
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


def _normalize(key: str) -> str:
    return "".join(ch for ch in key.lower() if ch.isalnum())


def transform_phi_fields(value, *, decrypt=False, _parent=None):
    """Recursively transform sensitive FHIR JSON fields without altering structure.

    Handles three shapes: a protected string, a protected list of strings (FHIR
    "given" and "line"), and a protected object whose sensitive value sits in a
    child "value" field (FHIR "telecom" and "identifier").
    """
    if isinstance(value, dict):
        transformed = {}
        for key, item in value.items():
            normalized = _normalize(key)
            protected = normalized in _PHI_KEYS or (
                normalized == "value" and _parent in _PHI_VALUE_PARENTS
            )
            if protected and isinstance(item, str):
                transformed[key] = decrypt_phi(item) if decrypt else encrypt_phi(item)
            elif isinstance(item, (dict, list)):
                transformed[key] = transform_phi_fields(item, decrypt=decrypt, _parent=normalized)
            else:
                transformed[key] = item
        return transformed
    if isinstance(value, list):
        return [transform_phi_fields(item, decrypt=decrypt, _parent=_parent) for item in value]
    if isinstance(value, str) and _parent in _PHI_KEYS:
        return decrypt_phi(value) if decrypt else encrypt_phi(value)
    return value
