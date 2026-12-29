from datetime import UTC, datetime

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.user import User, UserRole
from app.services.auth import AuthService
from app.utils.jwt_tokens import read_claim

security = HTTPBearer(auto_error=False)

# Roles whose sessions must be protected by a second factor. A password alone
# must never be enough to reach patient data or an administrative surface.
MFA_REQUIRED_ROLES = frozenset({
    UserRole.ADMIN,
    UserRole.PROVIDER,
    UserRole.SUPER_ADMIN,
    UserRole.HOSPITAL_ADMIN,
    UserRole.DOCTOR,
    UserRole.NURSE,
})


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
    db: AsyncSession = Depends(get_db),
) -> User:
    if not credentials:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authenticated")
    # A login MFA challenge token is only valid on /auth/mfa/verify; using it
    # on any other endpoint is forbidden, not merely an invalid token.
    if read_claim(credentials.credentials, "type") == "mfa_challenge":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="MFA verification required")
    auth_service = AuthService(db)
    user = await auth_service.verify_token(credentials.credentials)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is deactivated")
    if user.locked_until and user.locked_until > datetime.now(UTC):
        raise HTTPException(status_code=status.HTTP_423_LOCKED, detail="Account is locked")
    return user


def require_role(*roles: UserRole):
    async def role_checker(current_user: User = Depends(get_current_user)):
        if current_user.role not in roles:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")
        return current_user
    async def role_with_mfa(current_user: User = Depends(role_checker)):
        if current_user.role in MFA_REQUIRED_ROLES and not current_user.mfa_enabled:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="MFA must be enabled for this role. Call POST /auth/mfa/setup to configure.",
            )
        return current_user
    if MFA_REQUIRED_ROLES.intersection(roles):
        return role_with_mfa
    return role_checker


async def require_mfa_enabled(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role in MFA_REQUIRED_ROLES and not current_user.mfa_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="MFA must be enabled for this role. Call POST /auth/mfa/setup to configure.",
        )
    return current_user
