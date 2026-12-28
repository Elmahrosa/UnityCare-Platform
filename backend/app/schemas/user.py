import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field

from app.models.user import UserRole


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    full_name: str
    locale: str = "en"


class UserResponse(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    role: UserRole
    mfa_enabled: bool
    is_active: bool
    locale: str
    created_at: datetime

    model_config = {"from_attributes": True}


class LoginRequest(BaseModel):
    email: str
    password: str = Field(..., max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class MFAChallengeResponse(BaseModel):
    """Issued instead of access/refresh tokens when the account has MFA enabled."""

    mfa_required: bool = True
    challenge_token: str
    token_type: str = "mfa_challenge"
    expires_in: int


class RefreshRequest(BaseModel):
    refresh_token: str | None = None


class LogoutRequest(BaseModel):
    refresh_token: str | None = None


class MFASetupRequest(BaseModel):
    password: str = Field(..., max_length=128)
    # Required when the account already has an authenticator enrolled.
    code: str | None = None


class MFAEnableRequest(BaseModel):
    password: str = Field(..., max_length=128)
    # A valid TOTP code for the newly generated pending secret.
    code: str
    # Proof of the existing authenticator or an unused recovery code when
    # re-enrolling an already-enabled account.
    proof_code: str | None = None


class MFAVerifyRequest(BaseModel):
    code: str
    challenge_token: str | None = None


class MFADisableRequest(BaseModel):
    password: str = Field(..., max_length=128)


class MFASetupResponse(BaseModel):
    secret: str
    provisioning_uri: str


class UserUpdate(BaseModel):
    full_name: str | None = None
    locale: str | None = None
