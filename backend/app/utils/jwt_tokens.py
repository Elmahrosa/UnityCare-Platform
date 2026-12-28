"""Small JWT inspection helpers shared by middleware and the auth service."""

import jwt
from jwt.exceptions import PyJWTError

from app.config import settings


def read_claim(token: str, claim: str) -> str | None:
    """Read a claim from a signed JWT without trusting unverified input."""
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except PyJWTError:
        return None
    value = payload.get(claim)
    return value if isinstance(value, str) else None
