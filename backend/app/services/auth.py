import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pyotp
from jwt.exceptions import PyJWTError
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.user import MFAChallenge, MFARecoveryCode, Session, User, UserRole
from app.utils.mfa_crypto import decrypt_mfa_secret, encrypt_mfa_secret
from app.utils.security import hash_password, verify_password

RECOVERY_CODE_COUNT = 10


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _hash_recovery_code(code: str) -> str:
    return hashlib.sha256(code.strip().upper().encode("utf-8")).hexdigest()


def _is_expired(expires_at: datetime) -> bool:
    # SQLite stores naive datetimes; treat them as UTC.
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    return expires_at <= datetime.now(UTC)


class AuthService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def register(self, email: str, password: str, full_name: str, role: UserRole = UserRole.PATIENT, locale: str = "en") -> User:
        existing = await self.db.execute(select(User).where(User.email == email))
        if existing.scalar_one_or_none():
            raise ValueError("Email already registered")
        user = User(
            email=email,
            password_hash=hash_password(password),
            full_name=full_name,
            role=role,
            locale=locale,
        )
        self.db.add(user)
        await self.db.flush()
        return user

    async def authenticate(self, email: str, password: str) -> User | None:
        result = await self.db.execute(select(User).where(User.email == email))
        user = result.scalar_one_or_none()
        if not user:
            return None
        if user.locked_until and user.locked_until > datetime.now(UTC):
            return None
        if not verify_password(password, user.password_hash):
            user.failed_login_attempts += 1
            if user.failed_login_attempts >= 5:
                user.locked_until = datetime.now(UTC) + timedelta(minutes=15)
            await self.db.flush()
            return None
        user.failed_login_attempts = 0
        user.locked_until = None
        await self.db.flush()
        return user

    def create_access_token(self, user: User, session_id: uuid.UUID | None = None) -> str:
        payload = {
            "sub": str(user.id),
            "type": "access",
            "email": user.email,
            "role": user.role.value,
            "iat": datetime.now(UTC),
            "exp": datetime.now(UTC) + timedelta(minutes=settings.access_token_expire_minutes),
        }
        if session_id is not None:
            payload["sid"] = str(session_id)
        return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)

    def create_refresh_token(self, user: User, session_id: uuid.UUID | None = None) -> str:
        payload = {
            "sub": str(user.id),
            "type": "refresh",
            "iat": datetime.now(UTC),
            "exp": datetime.now(UTC) + timedelta(days=settings.refresh_token_expire_days),
        }
        if session_id is not None:
            payload["sid"] = str(session_id)
        return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)

    async def create_session(self, user: User, refresh_token: str) -> Session:
        session = Session(
            user_id=user.id,
            refresh_token_hash=hash_token(refresh_token),
            is_active=True,
            expires_at=datetime.now(UTC) + timedelta(days=settings.refresh_token_expire_days),
        )
        self.db.add(session)
        await self.db.flush()
        return session

    async def issue_session_tokens(self, user: User) -> tuple[str, str, Session]:
        """Create a server-side session and bind its id to both tokens."""
        pending_session = Session(
            user_id=user.id,
            refresh_token_hash="",
            is_active=True,
            expires_at=datetime.now(UTC) + timedelta(days=settings.refresh_token_expire_days),
        )
        self.db.add(pending_session)
        await self.db.flush()
        refresh_token = self.create_refresh_token(user, pending_session.id)
        pending_session.refresh_token_hash = hash_token(refresh_token)
        access_token = self.create_access_token(user, pending_session.id)
        await self.db.flush()
        return access_token, refresh_token, pending_session

    async def verify_token(self, token: str) -> User | None:
        try:
            payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
            if payload.get("type") != "access":
                return None
            user_id = payload.get("sub")
            if not user_id:
                return None
            try:
                user_uuid = uuid.UUID(user_id)
            except (ValueError, TypeError):
                return None
            session_id = payload.get("sid")
            if session_id is not None:
                try:
                    session_uuid = uuid.UUID(session_id)
                except (ValueError, TypeError):
                    return None
                result = await self.db.execute(select(Session).where(Session.id == session_uuid))
                session = result.scalar_one_or_none()
                if not session or not session.is_active or _is_expired(session.expires_at):
                    return None
            result = await self.db.execute(select(User).where(User.id == user_uuid))
            return result.scalar_one_or_none()
        except PyJWTError:
            return None

    async def verify_refresh_token(self, token: str) -> tuple[User, Session] | None:
        try:
            payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        except PyJWTError:
            return None
        if payload.get("type") != "refresh" or not payload.get("sid"):
            return None
        try:
            user_uuid = uuid.UUID(payload["sub"])
            session_uuid = uuid.UUID(payload["sid"])
        except (ValueError, TypeError, KeyError):
            return None
        result = await self.db.execute(select(Session).where(Session.id == session_uuid))
        session = result.scalar_one_or_none()
        if (
            not session
            or not session.is_active
            or session.user_id != user_uuid
            or _is_expired(session.expires_at)
            or not hmac.compare_digest(session.refresh_token_hash, hash_token(token))
        ):
            return None
        result = await self.db.execute(select(User).where(User.id == user_uuid))
        user = result.scalar_one_or_none()
        if not user or not user.is_active or (user.locked_until and user.locked_until > datetime.now(UTC)):
            return None
        return user, session

    async def rotate_session(self, user: User, session: Session) -> tuple[str, str]:
        """Issue a new refresh token and revoke the old session."""
        access_token, refresh_token, _new_session = await self.issue_session_tokens(user)
        session.is_active = False
        await self.db.flush()
        return access_token, refresh_token

    async def revoke_session(self, session: Session) -> None:
        session.is_active = False
        await self.db.flush()

    async def revoke_user_sessions(self, user_id: uuid.UUID, session_id: uuid.UUID | None = None) -> int:
        stmt = delete(Session).where(Session.user_id == user_id, Session.is_active.is_(True))
        if session_id is not None:
            stmt = stmt.where(Session.id == session_id)
        result = await self.db.execute(stmt)
        await self.db.flush()
        return result.rowcount or 0

    # === MFA login challenge ===

    async def create_mfa_challenge(self, user: User) -> tuple[str, MFAChallenge]:
        now = datetime.now(UTC)
        expires_at = now + timedelta(seconds=settings.mfa_challenge_expire_seconds)
        challenge = MFAChallenge(user_id=user.id, expires_at=expires_at)
        self.db.add(challenge)
        await self.db.flush()
        payload = {
            "sub": str(user.id),
            "type": "mfa_challenge",
            "jti": str(challenge.id),
            "iat": now,
            "exp": expires_at,
        }
        return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm), challenge

    async def verify_mfa_challenge(self, token: str) -> tuple[User, MFAChallenge] | None:
        try:
            payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        except PyJWTError:
            return None
        if payload.get("type") != "mfa_challenge" or not payload.get("jti"):
            return None
        try:
            challenge_id = uuid.UUID(payload["jti"])
            user_id = uuid.UUID(payload["sub"])
        except (ValueError, TypeError, KeyError):
            return None
        result = await self.db.execute(select(MFAChallenge).where(MFAChallenge.id == challenge_id))
        challenge = result.scalar_one_or_none()
        if (
            not challenge
            or challenge.consumed_at is not None
            or _is_expired(challenge.expires_at)
            or challenge.user_id != user_id
        ):
            return None
        result = await self.db.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        if not user or not user.is_active or (user.locked_until and user.locked_until > datetime.now(UTC)):
            return None
        return user, challenge

    async def consume_mfa_challenge(self, challenge: MFAChallenge) -> None:
        challenge.consumed_at = datetime.now(UTC)
        # Expire any other pending challenges for this user on successful MFA.
        await self.db.execute(
            delete(MFAChallenge).where(
                MFAChallenge.user_id == challenge.user_id,
                MFAChallenge.consumed_at.is_(None),
                MFAChallenge.id != challenge.id,
            )
        )
        await self.db.flush()

    # === MFA enrolment and verification ===

    def generate_mfa_secret(self, user: User) -> tuple[str, str]:
        """Generate a new TOTP secret; only the encrypted form is persisted."""
        secret = pyotp.random_base32()
        user.mfa_secret = encrypt_mfa_secret(secret)
        totp = pyotp.TOTP(secret)
        provisioning_uri = totp.provisioning_uri(name=user.email, issuer_name=settings.app_name)
        return secret, provisioning_uri

    async def issue_recovery_codes(self, user: User) -> list[str]:
        await self.db.execute(delete(MFARecoveryCode).where(MFARecoveryCode.user_id == user.id))
        codes = [f"{secrets.token_hex(3)}-{secrets.token_hex(3)}".upper() for _ in range(RECOVERY_CODE_COUNT)]
        for code in codes:
            self.db.add(MFARecoveryCode(user_id=user.id, code_hash=_hash_recovery_code(code)))
        await self.db.flush()
        return codes

    async def consume_recovery_code(self, user: User, code: str) -> bool:
        if not code:
            return False
        result = await self.db.execute(
            select(MFARecoveryCode).where(
                MFARecoveryCode.user_id == user.id,
                MFARecoveryCode.used_at.is_(None),
            )
        )
        candidate = _hash_recovery_code(code)
        for row in result.scalars().all():
            if hmac.compare_digest(row.code_hash, candidate):
                row.used_at = datetime.now(UTC)
                await self.db.flush()
                return True
        return False

    async def verify_enrolment_proof(self, user: User, password: str, code: str | None) -> None:
        """Require the current password, plus TOTP or an unused recovery code.

        Accounts that have not enrolled an authenticator yet cannot present a
        TOTP or recovery code; their current password is the proof for initial
        setup. Any account with MFA already enabled must also present a valid
        TOTP code or an unused recovery code, preventing a stolen access token
        from re-enrolling an authenticator.
        """
        if not verify_password(password, user.password_hash):
            raise PermissionError("Invalid password")
        if not user.mfa_enabled:
            return
        if code and (self.verify_mfa(user, code) or await self.consume_recovery_code(user, code)):
            return
        raise PermissionError("A valid MFA code or unused recovery code is required")

    async def enable_mfa(self, user: User, code: str) -> bool:
        if not user.mfa_secret or not self.verify_mfa(user, code):
            return False
        user.mfa_enabled = True
        await self.db.flush()
        return True

    async def disable_mfa(self, user: User) -> None:
        user.mfa_secret = None
        user.mfa_enabled = False
        await self.db.execute(delete(MFARecoveryCode).where(MFARecoveryCode.user_id == user.id))
        await self.db.execute(delete(MFAChallenge).where(MFAChallenge.user_id == user.id))
        await self.db.flush()

    @staticmethod
    def verify_mfa(user: User, code: str) -> bool:
        if not user.mfa_secret:
            return False
        secret = decrypt_mfa_secret(user.mfa_secret)
        return pyotp.TOTP(secret).verify(code)

    async def get_user_by_id(self, user_id: uuid.UUID) -> User | None:
        result = await self.db.execute(select(User).where(User.id == user_id))
        return result.scalar_one_or_none()

    async def register_failed_mfa_attempt(self, user: User) -> None:
        """Count a wrong TOTP code against the account, the same way a wrong
        password is counted. The lockout is per account, so it holds even when
        the caller can spoof its source address."""
        user.failed_login_attempts += 1
        if user.failed_login_attempts >= 5:
            user.locked_until = datetime.now(UTC) + timedelta(minutes=15)
            await self.db.execute(
                delete(MFAChallenge).where(
                    MFAChallenge.user_id == user.id,
                    MFAChallenge.consumed_at.is_(None),
                )
            )
        await self.db.flush()

    async def list_users(self, skip: int = 0, limit: int = 100, hospital_id: uuid.UUID | None = None) -> list:
        stmt = select(User)
        if hospital_id is not None:
            stmt = stmt.where(User.hospital_id == hospital_id)
        result = await self.db.execute(stmt.offset(skip).limit(limit))
        return list(result.scalars().all())
