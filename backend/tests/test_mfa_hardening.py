"""MFA session gating, enrolment proof, refresh/logout, and TOTP encryption."""

import uuid

import pyotp
import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import MFAChallenge, MFARecoveryCode, Session, User, UserRole
from app.services.auth import AuthService
from app.utils.mfa_crypto import (
    CIPHER_PREFIX,
    decrypt_mfa_secret,
    encrypt_mfa_secret,
    is_encrypted_secret,
)
from app.utils.security import hash_password


async def _make_user(db_session: AsyncSession, email: str, password: str = "TestPass123!", role=UserRole.DOCTOR, mfa_enabled: bool = False) -> User:
    auth = AuthService(db_session)
    user = await auth.register(email=email, password=password, full_name=email.split("@")[0], role=role)
    if mfa_enabled:
        secret, _ = auth.generate_mfa_secret(user)
        assert await auth.enable_mfa(user, pyotp.TOTP(secret).now())
        await auth.issue_recovery_codes(user)
    await db_session.flush()
    return user


async def _enrol_via_api(client: AsyncClient, email: str, password: str) -> tuple[str, list[str]]:
    headers = {"Authorization": f"Bearer {(await client.post('/api/v1/auth/login', json={'email': email, 'password': password})).json()['access_token']}"}
    setup = await client.post("/api/v1/auth/mfa/setup", json={"password": password}, headers=headers)
    assert setup.status_code == 200, setup.text
    secret = setup.json()["secret"]
    enable = await client.post(
        "/api/v1/auth/mfa/enable",
        json={"password": password, "code": pyotp.TOTP(secret).now()},
        headers=headers,
    )
    assert enable.status_code == 200, enable.text
    return secret, enable.json()["recovery_codes"]


class TestMFAGatesSession:
    async def test_login_returns_only_challenge_and_verify_issues_tokens(self, client: AsyncClient, db_session: AsyncSession):
        email = "mfa-gate@test.com"
        password = "TestPass123!"
        user = await _make_user(db_session, email, password, mfa_enabled=True)
        secret = decrypt_mfa_secret(user.mfa_secret)

        resp = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
        assert resp.status_code == 200
        data = resp.json()
        assert "challenge_token" in data
        assert data["mfa_required"] is True
        assert "access_token" not in data and "refresh_token" not in data
        challenge = data["challenge_token"]

        # Challenge token is forbidden on every normal endpoint.
        headers = {"Authorization": f"Bearer {challenge}"}
        for method, path in [("get", "/api/v1/admin/users/me"), ("get", "/api/v1/auth/me/export")]:
            denied = await client.request(method, path, headers=headers)
            assert denied.status_code == 403, (path, denied.text)

        bad = await client.post("/api/v1/auth/mfa/verify", json={"code": "000000"}, headers=headers)
        assert bad.status_code == 400

        verified = await client.post("/api/v1/auth/mfa/verify", json={"code": pyotp.TOTP(secret).now()}, headers=headers)
        assert verified.status_code == 200, verified.text
        tokens = verified.json()
        assert tokens["access_token"] and tokens["refresh_token"]
        me = await client.get("/api/v1/admin/users/me", headers={"Authorization": f"Bearer {tokens['access_token']}"})
        assert me.status_code == 200
        assert me.json()["email"] == email

        # Challenge is single-use.
        replay = await client.post("/api/v1/auth/mfa/verify", json={"code": pyotp.TOTP(secret).now()}, headers=headers)
        assert replay.status_code == 401


class TestMFAEnrolmentProof:
    async def test_setup_and_enable_require_password_and_totp_or_recovery_code(self, client: AsyncClient, db_session: AsyncSession):
        email = "mfa-proof@test.com"
        password = "TestPass123!"
        user = await _make_user(db_session, email, password, mfa_enabled=True)
        current_secret = decrypt_mfa_secret(user.mfa_secret)
        recovery = (await db_session.execute(select(MFARecoveryCode).where(MFARecoveryCode.user_id == user.id))).scalars().all()
        assert recovery

        # Simulate a stolen access token held by an attacker who does not know
        # the password or the authenticator.
        stolen_headers = {"Authorization": f"Bearer {AuthService(db_session).create_access_token(user)}"}

        no_password = await client.post("/api/v1/auth/mfa/setup", json={}, headers=stolen_headers)
        assert no_password.status_code == 422
        wrong_password = await client.post("/api/v1/auth/mfa/setup", json={"password": "WrongPass1!"}, headers=stolen_headers)
        assert wrong_password.status_code == 400
        password_only = await client.post("/api/v1/auth/mfa/setup", json={"password": password}, headers=stolen_headers)
        assert password_only.status_code == 400
        bad_code = await client.post(
            "/api/v1/auth/mfa/setup", json={"password": password, "code": "000000"}, headers=stolen_headers
        )
        assert bad_code.status_code == 400

        # Current password + valid TOTP permits setup.
        setup = await client.post(
            "/api/v1/auth/mfa/setup",
            json={"password": password, "code": pyotp.TOTP(current_secret).now()},
            headers=stolen_headers,
        )
        assert setup.status_code == 200, setup.text
        new_secret = setup.json()["secret"]
        new_code = pyotp.TOTP(new_secret).now()

        # Enable without password or without proof of the existing authenticator fails.
        assert (
            await client.post("/api/v1/auth/mfa/enable", json={"code": new_code}, headers=stolen_headers)
        ).status_code == 422
        assert (
            await client.post(
                "/api/v1/auth/mfa/enable",
                json={"password": password, "code": new_code},
                headers=stolen_headers,
            )
        ).status_code == 400
        assert (
            await client.post(
                "/api/v1/auth/mfa/enable",
                json={"password": "WrongPass1!", "code": new_code, "proof_code": pyotp.TOTP(current_secret).now()},
                headers=stolen_headers,
            )
        ).status_code == 400

        # Current password + an unused recovery code proves enrolment.
        from hashlib import sha256

        raw_recovery = "AAAAAA-BBBBBB"
        db_session.add(MFARecoveryCode(user_id=user.id, code_hash=sha256(raw_recovery.encode()).hexdigest()))
        await db_session.flush()
        enabled = await client.post(
            "/api/v1/auth/mfa/enable",
            json={"password": password, "code": new_code, "proof_code": raw_recovery},
            headers=stolen_headers,
        )
        assert enabled.status_code == 200, enabled.text
        assert len(enabled.json()["recovery_codes"]) == 10

        # That recovery code is now used and cannot prove a second enrolment.
        setup2 = await client.post(
            "/api/v1/auth/mfa/setup",
            json={"password": password, "code": raw_recovery},
            headers=stolen_headers,
        )
        assert setup2.status_code == 400

    async def test_initial_enrolment_still_works_with_current_password(self, client: AsyncClient, db_session: AsyncSession):
        email = "mfa-initial@test.com"
        password = "TestPass123!"
        await _make_user(db_session, email, password, mfa_enabled=False)
        secret, codes = await _enrol_via_api(client, email, password)
        assert is_encrypted_secret((await db_session.execute(select(User).where(User.email == email))).scalar_one().mfa_secret)
        assert len(codes) == 10
        assert pyotp.TOTP(decrypt_mfa_secret(secret)).now() == pyotp.TOTP(secret).now()


class TestRefreshAndLogout:
    async def test_refresh_rotates_and_logout_revokes_session(self, client: AsyncClient, db_session: AsyncSession):
        email = "refresh-logout@test.com"
        password = "TestPass123!"
        await _make_user(db_session, email, password, mfa_enabled=False)

        login = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
        assert login.status_code == 200
        tokens = login.json()
        old_refresh = tokens["refresh_token"]

        refresh = await client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh})
        assert refresh.status_code == 200, refresh.text
        rotated = refresh.json()
        assert rotated["refresh_token"] != old_refresh
        assert rotated["access_token"] != tokens["access_token"]

        old_reuse = await client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh})
        assert old_reuse.status_code == 401

        # Frontend calls POST /auth/logout with no body using the access token.
        logout = await client.post(
            "/api/v1/auth/logout", headers={"Authorization": f"Bearer {rotated['access_token']}"}
        )
        assert logout.status_code == 200, logout.text

        me = await client.get("/api/v1/admin/users/me", headers={"Authorization": f"Bearer {rotated['access_token']}"})
        assert me.status_code == 401
        dead_refresh = await client.post("/api/v1/auth/refresh", json={"refresh_token": rotated["refresh_token"]})
        assert dead_refresh.status_code == 401

        active_sessions = (
            await db_session.execute(select(Session).where(Session.user_id == (await db_session.execute(select(User).where(User.email == email))).scalar_one().id, Session.is_active.is_(True)))
        ).scalars().all()
        assert active_sessions == []


class TestTOTPSecretsEncrypted:
    async def test_totp_secret_encrypted_at_rest_and_decrypted_only_on_verify(self, client: AsyncClient, db_session: AsyncSession):
        email = "mfa-crypto@test.com"
        password = "TestPass123!"
        await _make_user(db_session, email, password, mfa_enabled=False)
        secret, _ = await _enrol_via_api(client, email, password)
        user = (await db_session.execute(select(User).where(User.email == email))).scalar_one()
        assert user.mfa_enabled is True
        assert user.mfa_secret != secret
        assert user.mfa_secret.startswith(CIPHER_PREFIX)

        # Verify what is actually stored in the database column.
        raw = (await db_session.execute(text("SELECT mfa_secret FROM users WHERE email = :email"), {"email": email})).scalar_one()
        assert raw.startswith(CIPHER_PREFIX) and secret not in raw
        assert decrypt_mfa_secret(raw) == secret
        assert AuthService.verify_mfa(user, pyotp.TOTP(secret).now()) is True
        assert AuthService.verify_mfa(user, "000000") is False

        # Legacy plaintext rows are still handled by the migration/decrypt path.
        legacy = encrypt_mfa_secret("LEGACYPLAINTEXTSECRET")
        assert legacy.startswith(CIPHER_PREFIX)
        assert decrypt_mfa_secret("LEGACYPLAINTEXTSECRET") == "LEGACYPLAINTEXTSECRET"

        from pathlib import Path

        source = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "007_mfa_session_hardening.py"
        body = source.read_text(encoding="utf-8")
        assert "encrypt_mfa_secret(secret)" in body
        assert "decrypt_mfa_secret(secret)" in body


class TestDemoAccountsUnchanged:
    @pytest.mark.parametrize("email,role", [("demo.doctor@example.com", UserRole.DOCTOR), ("demo.patient1@example.com", UserRole.PATIENT)])
    async def test_demo_accounts_without_mfa_login_as_before(self, client: AsyncClient, db_session: AsyncSession, email: str, role: UserRole):
        await _make_user(db_session, email, "DemoPass123!", role=role, mfa_enabled=False)
        resp = await client.post("/api/v1/auth/login", json={"email": email, "password": "DemoPass123!"})
        assert resp.status_code == 200
        data = resp.json()
        assert "access_token" in data and "refresh_token" in data
        assert "challenge_token" not in data
        me = await client.get("/api/v1/admin/users/me", headers={"Authorization": f"Bearer {data['access_token']}"})
        assert me.status_code == 200


class TestScriptedMFAProof:
    async def test_full_mfa_lifecycle_scripted_proof(self, client: AsyncClient, db_session: AsyncSession):
        email = "mfa-script@test.com"
        password = "TestPass123!"
        user = await _make_user(db_session, email, password, mfa_enabled=True)
        secret = decrypt_mfa_secret(user.mfa_secret)

        # 1. Login returns only a challenge token.
        login = (await client.post("/api/v1/auth/login", json={"email": email, "password": password})).json()
        assert set(login) == {"mfa_required", "challenge_token", "token_type", "expires_in"}
        challenge = login["challenge_token"]
        assert (await client.get("/api/v1/admin/users/me", headers={"Authorization": f"Bearer {challenge}"})).status_code == 403

        # 2. Verify with TOTP issues real tokens.
        verified = (
            await client.post("/api/v1/auth/mfa/verify", json={"code": pyotp.TOTP(secret).now()}, headers={"Authorization": f"Bearer {challenge}"})
        ).json()
        assert verified["access_token"] and verified["refresh_token"]
        assert (await client.get("/api/v1/admin/users/me", headers={"Authorization": f"Bearer {verified['access_token']}"})).status_code == 200

        # 3. Refresh rotates the refresh token.
        rotated = (await client.post("/api/v1/auth/refresh", json={"refresh_token": verified["refresh_token"]})).json()
        assert rotated["refresh_token"] != verified["refresh_token"]
        assert (await client.post("/api/v1/auth/refresh", json={"refresh_token": verified["refresh_token"]})).status_code == 401

        # 4. Logout kills the session.
        assert (await client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {rotated['access_token']}"})).status_code == 200
        assert (await client.get("/api/v1/admin/users/me", headers={"Authorization": f"Bearer {rotated['access_token']}"})).status_code == 401
        assert (await client.post("/api/v1/auth/refresh", json={"refresh_token": rotated["refresh_token"]})).status_code == 401
        assert (await db_session.execute(select(MFAChallenge).where(MFAChallenge.user_id == user.id, MFAChallenge.consumed_at.is_(None)))).scalars().all() == []


def test_migration_007_encrypts_legacy_plaintext_secrets(monkeypatch):
    """The upgrade path encrypts existing rows and downgrade reverses it."""
    import importlib.util
    from pathlib import Path

    import sqlalchemy as sa

    migration_path = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "007_mfa_session_hardening.py"
    spec = importlib.util.spec_from_file_location("m007", migration_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE users (id VARCHAR(36) PRIMARY KEY, mfa_secret VARCHAR(255))"))
        conn.execute(sa.text("INSERT INTO users VALUES ('11111111-1111-1111-1111-111111111111', 'JBSWY3DPEHPK3PXP')"))
        conn.execute(sa.text("INSERT INTO users VALUES ('22222222-2222-2222-2222-222222222222', NULL)"))

    created, dropped = [], []
    connection = engine.connect()
    monkeypatch.setattr(mod.op, "get_bind", lambda: connection)
    monkeypatch.setattr(mod.op, "create_table", lambda name, *a, **kw: created.append(name))
    monkeypatch.setattr(mod.op, "create_index", lambda *a, **kw: None)
    monkeypatch.setattr(mod.op, "drop_index", lambda *a, **kw: None)
    monkeypatch.setattr(mod.op, "drop_table", lambda name, *a, **kw: dropped.append(name))

    mod.upgrade()
    connection.commit()
    assert set(created) == {"mfa_recovery_codes", "mfa_challenges"}
    with engine.connect() as conn:
        rows = dict(conn.execute(sa.text("SELECT id, mfa_secret FROM users")).all())
    stored = rows["11111111-1111-1111-1111-111111111111"]
    assert is_encrypted_secret(stored)
    assert decrypt_mfa_secret(stored) == "JBSWY3DPEHPK3PXP"
    assert rows["22222222-2222-2222-2222-222222222222"] is None

    mod.downgrade()
    connection.commit()
    connection.close()
    assert set(dropped) == {"mfa_challenges", "mfa_recovery_codes"}
    with engine.connect() as conn:
        restored = conn.execute(sa.text("SELECT mfa_secret FROM users WHERE id = '11111111-1111-1111-1111-111111111111'")).scalar_one()
    assert restored == "JBSWY3DPEHPK3PXP"


class TestPrivilegedRolesRequireMFA:
    @pytest.mark.parametrize("role", [UserRole.SUPER_ADMIN, UserRole.HOSPITAL_ADMIN, UserRole.DOCTOR, UserRole.NURSE])
    async def test_role_without_mfa_is_refused_at_the_endpoint(
        self, client: AsyncClient, db_session: AsyncSession, test_hospital, role: UserRole,
    ):
        user = User(
            id=uuid.uuid4(), email=f"no-mfa-{role.value}@test.com",
            password_hash=hash_password("TestPass123!"),
            full_name="No MFA User", role=role, hospital_id=test_hospital.id, locale="en",
        )
        db_session.add(user)
        await db_session.flush()
        headers = {"Authorization": f"Bearer {AuthService(db_session).create_access_token(user)}"}
        resp = await client.get("/api/v1/fhir/Patient", headers=headers)
        assert resp.status_code == 403
        assert "MFA must be enabled" in resp.json()["detail"]

    async def test_enrolled_role_reaches_the_endpoint(
        self, client: AsyncClient, db_session: AsyncSession, test_hospital,
    ):
        user = User(
            id=uuid.uuid4(), email="mfa-nurse@test.com",
            password_hash=hash_password("TestPass123!"),
            full_name="Enrolled Nurse", role=UserRole.NURSE,
            hospital_id=test_hospital.id, mfa_enabled=True, locale="en",
        )
        db_session.add(user)
        await db_session.flush()
        headers = {"Authorization": f"Bearer {AuthService(db_session).create_access_token(user)}"}
        resp = await client.get("/api/v1/fhir/Patient", headers=headers)
        assert resp.status_code == 200


class TestMFAVerifyAttemptLimit:
    async def test_five_wrong_codes_lock_the_account(self, client: AsyncClient, db_session: AsyncSession):
        email = "mfa-limit@test.com"
        password = "TestPass123!"
        # Keep the ORM instance alive: on SQLite a reload would return
        # locked_until naive, which authenticate() cannot compare to aware UTC.
        user = await _make_user(db_session, email, password, mfa_enabled=True)
        login = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
        assert login.status_code == 200
        headers = {"Authorization": f"Bearer {login.json()['challenge_token']}"}

        for _ in range(4):
            bad = await client.post("/api/v1/auth/mfa/verify", json={"code": "000000"}, headers=headers)
            assert bad.status_code == 400
        fifth = await client.post("/api/v1/auth/mfa/verify", json={"code": "000000"}, headers=headers)
        assert fifth.status_code == 400
        sixth = await client.post("/api/v1/auth/mfa/verify", json={"code": "000000"}, headers=headers)
        assert sixth.status_code == 401
        locked = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
        assert locked.status_code == 401
