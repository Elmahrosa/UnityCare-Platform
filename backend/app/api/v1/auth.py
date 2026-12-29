from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.middleware.auth import get_current_user
from app.models.consent import Consent
from app.models.user import User, UserRole
from app.schemas.user import (
    LoginRequest,
    LogoutRequest,
    MFAChallengeResponse,
    MFADisableRequest,
    MFAEnableRequest,
    MFASetupRequest,
    MFASetupResponse,
    MFAVerifyRequest,
    RefreshRequest,
    TokenResponse,
    UserCreate,
    UserResponse,
)
from app.services.audit import AuditService
from app.services.auth import AuthService
from app.utils.jwt_tokens import read_claim
from app.utils.security import verify_password

router = APIRouter(prefix="/auth", tags=["Authentication"])
bearer = HTTPBearer(auto_error=False)


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def register(data: UserCreate, db: AsyncSession = Depends(get_db)):
    auth = AuthService(db)
    try:
        # Role is never taken from the request body: self-registration always
        # creates a PATIENT. Staff roles are assigned by an administrator.
        user = await auth.register(
            email=data.email,
            password=data.password,
            full_name=data.full_name,
            role=UserRole.PATIENT,
            locale=data.locale,
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    audit = AuditService(db)
    await audit.log_event("user.registered", "user", actor_id=user.id, actor_email=user.email)
    return user


@router.post("/login", response_model=TokenResponse | MFAChallengeResponse)
async def login(data: LoginRequest, db: AsyncSession = Depends(get_db)):
    auth = AuthService(db)
    user = await auth.authenticate(data.email, data.password)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    audit = AuditService(db)
    if user.mfa_enabled:
        # MFA gates the session: no access or refresh token is issued until
        # /auth/mfa/verify succeeds with a valid TOTP code.
        challenge_token, _ = await auth.create_mfa_challenge(user)
        await audit.log_event("user.mfa_challenge_issued", "user", actor_id=user.id, actor_email=user.email)
        return MFAChallengeResponse(
            challenge_token=challenge_token,
            expires_in=settings.mfa_challenge_expire_seconds,
        )
    access_token, refresh_token, _ = await auth.issue_session_tokens(user)
    await audit.log_event("user.login", "user", actor_id=user.id, actor_email=user.email)
    return TokenResponse(access_token=access_token, refresh_token=refresh_token, expires_in=900)


@router.post("/mfa/setup", response_model=MFASetupResponse)
async def mfa_setup(
    data: MFASetupRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    auth = AuthService(db)
    try:
        await auth.verify_enrolment_proof(current_user, data.password, data.code)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    secret, provisioning_uri = auth.generate_mfa_secret(current_user)
    await db.flush()
    return MFASetupResponse(secret=secret, provisioning_uri=provisioning_uri)


@router.post("/mfa/enable")
async def mfa_enable(
    data: MFAEnableRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    auth = AuthService(db)
    try:
        # Password is always required. An already-enrolled account must also
        # prove possession of its existing authenticator or an unused recovery
        # code before it may re-enrol a new one.
        if current_user.mfa_enabled and not data.proof_code:
            raise PermissionError("A valid MFA code or unused recovery code is required")
        await auth.verify_enrolment_proof(current_user, data.password, data.proof_code)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    if not await auth.enable_mfa(current_user, data.code):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid MFA code")
    recovery_codes = await auth.issue_recovery_codes(current_user)
    return {"detail": "MFA enabled successfully", "recovery_codes": recovery_codes}


@router.post("/mfa/disable")
async def mfa_disable(data: MFADisableRequest, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    if not verify_password(data.password, current_user.password_hash):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid password")
    auth = AuthService(db)
    await auth.disable_mfa(current_user)
    return {"detail": "MFA disabled successfully"}


@router.post("/mfa/verify", response_model=TokenResponse)
async def mfa_verify(
    data: MFAVerifyRequest,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db),
):
    auth = AuthService(db)
    challenge_token = data.challenge_token or (credentials.credentials if credentials else None)
    if not challenge_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired MFA challenge")
    verified = await auth.verify_mfa_challenge(challenge_token)
    if not verified:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired MFA challenge")
    user, challenge = verified
    if not AuthService.verify_mfa(user, data.code):
        await auth.register_failed_mfa_attempt(user)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid MFA code")
    await auth.consume_mfa_challenge(challenge)
    access_token, refresh_token, _ = await auth.issue_session_tokens(user)
    audit = AuditService(db)
    await audit.log_event("user.mfa_verified", "user", actor_id=user.id, actor_email=user.email)
    return TokenResponse(access_token=access_token, refresh_token=refresh_token, expires_in=900)


@router.post("/refresh", response_model=TokenResponse)
async def refresh(data: RefreshRequest | None = None, credentials: HTTPAuthorizationCredentials | None = Depends(bearer), db: AsyncSession = Depends(get_db)):
    auth = AuthService(db)
    refresh_token = (data.refresh_token if data else None) or (credentials.credentials if credentials else None)
    if not refresh_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired refresh token")
    verified = await auth.verify_refresh_token(refresh_token)
    if not verified:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired refresh token")
    user, session = verified
    access_token, new_refresh_token = await auth.rotate_session(user, session)
    audit = AuditService(db)
    await audit.log_event("user.token_refreshed", "user", actor_id=user.id, actor_email=user.email)
    return TokenResponse(access_token=access_token, refresh_token=new_refresh_token, expires_in=900)


@router.post("/logout")
async def logout(
    data: LogoutRequest | None = None,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    auth = AuthService(db)
    refresh_token = data.refresh_token if data else None
    if refresh_token:
        verified = await auth.verify_refresh_token(refresh_token)
        if verified and verified[0].id == current_user.id:
            await auth.revoke_session(verified[1])
        else:
            await auth.revoke_user_sessions(current_user.id)
    elif credentials:
        session_id = read_claim(credentials.credentials, "sid")
        if session_id:
            import uuid

            try:
                await auth.revoke_user_sessions(current_user.id, uuid.UUID(session_id))
            except ValueError:
                await auth.revoke_user_sessions(current_user.id)
        else:
            await auth.revoke_user_sessions(current_user.id)
    else:
        await auth.revoke_user_sessions(current_user.id)
    audit = AuditService(db)
    await audit.log_event("user.logout", "user", actor_id=current_user.id, actor_email=current_user.email)
    return {"detail": "Logged out successfully"}


@router.get("/me/export")
async def export_user_data(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """
    Export the current user's personal data in JSON format for GDPR data portability.
    """
    # Fetch consents for the user
    result = await db.execute(select(Consent).where(Consent.patient_id == current_user.id))
    consents = result.scalars().all()

    # Build the export data
    export_data = {
        "user": {
            "id": str(current_user.id),
            "email": current_user.email,
            "full_name": current_user.full_name,
            "role": current_user.role.value,
            "locale": current_user.locale,
            "mfa_enabled": current_user.mfa_enabled,
            "is_active": current_user.is_active,
            "created_at": current_user.created_at.isoformat(),
            "updated_at": current_user.updated_at.isoformat(),
        },
        "consents": [
            {
                "id": str(consent.id),
                "purpose": consent.purpose.value,
                "status": consent.status.value,
                "jurisdiction": consent.jurisdiction,
                "expires_at": consent.expires_at.isoformat() if consent.expires_at else None,
                "version": consent.version,
                "created_at": consent.created_at.isoformat(),
                "updated_at": consent.updated_at.isoformat(),
            }
            for consent in consents
        ],
    }
    return export_data
