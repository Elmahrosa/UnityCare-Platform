"""Encryption for TOTP secrets stored in the database.

The key comes from the MFA_ENCRYPTION_KEY environment variable (falling back to
ENCRYPTION_KEY, which is also env-only and validated in production). No key is
committed to the repository. A domain-separated SHA-256 derivation gives a
Fernet key so any sufficiently long secret can be used directly.

Secrets are decrypted only when a TOTP code is verified or when an enrolment
proof is checked; they are never returned from an API response after setup.
"""

import base64
import hashlib
import os

from cryptography.fernet import Fernet, InvalidToken

from app.config import settings

CIPHER_PREFIX = "enc:v1:"
_KEY_DOMAIN = b"unitycare-mfa-totp-v1"


def _fernet() -> Fernet:
    raw = os.environ.get("MFA_ENCRYPTION_KEY") or settings.mfa_encryption_key or settings.encryption_key
    if not raw:
        raise RuntimeError("MFA encryption key is not configured")
    digest = hashlib.sha256(_KEY_DOMAIN + b":" + raw.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def is_encrypted_secret(stored: str) -> bool:
    return stored.startswith(CIPHER_PREFIX)


def encrypt_mfa_secret(secret: str) -> str:
    return CIPHER_PREFIX + _fernet().encrypt(secret.encode("utf-8")).decode("ascii")


def decrypt_mfa_secret(stored: str) -> str:
    """Decrypt a stored TOTP secret; legacy plaintext rows are returned as-is."""
    if not is_encrypted_secret(stored):
        return stored
    try:
        return _fernet().decrypt(stored[len(CIPHER_PREFIX) :].encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("Unable to decrypt MFA secret") from exc
