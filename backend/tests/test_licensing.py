"""Offline licence: fingerprint, signature, expiry, grace window, startup."""

import hashlib
import importlib.util
import json
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.config import Settings
from app.models.audit import AuditEvent
from app.services import licensing
from app.services.licensing import (
    STATE_EXPIRED,
    STATE_FINGERPRINT_MISMATCH,
    STATE_GRACE,
    STATE_INVALID_SIGNATURE,
    STATE_MISSING,
    STATE_SITE_LIMIT,
    STATE_UNLICENSED,
    STATE_VALID,
    LicenceError,
    deployment_fingerprint,
    evaluate,
    public_key_to_base64,
    sign_payload,
    verify_envelope,
)

CLI_PATH = Path(__file__).resolve().parents[1] / "scripts" / "licence.py"


def make_settings(**overrides) -> Settings:
    values = {
        "environment": "development",
        "licence_enforce": True,
        "licence_grace_days": 30,
        "licence_support_contact": "",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def make_payload(fingerprint: str, **overrides) -> dict:
    payload = {
        "licence_id": "UCH-2026-TEST01",
        "customer": "Test Hospital Group",
        "hospital": "Test Hospital",
        "edition": "institutional",
        "beds": 200,
        "sites": 1,
        "issued_at": "2026-01-01",
        "expires_at": "2027-01-01",
        "fingerprint": fingerprint,
    }
    payload.update(overrides)
    return payload


def write_licence(tmp_path: Path, key: Ed25519PrivateKey, fingerprint: str, **overrides):
    payload = make_payload(fingerprint, **overrides)
    path = tmp_path / "test.licence"
    path.write_text(json.dumps(sign_payload(payload, key)), encoding="utf-8")
    return path, payload


class TestFingerprint:
    async def test_fingerprint_is_stable_and_namespaced(self, db_session):
        first = await deployment_fingerprint(db_session)
        second = await deployment_fingerprint(db_session)
        assert first == second
        assert first.startswith("sha256:")

    async def test_fingerprint_changes_with_hostname(self, db_session, monkeypatch):
        first = await deployment_fingerprint(db_session)
        monkeypatch.setattr(licensing.socket, "gethostname", lambda: "another-host")
        second = await deployment_fingerprint(db_session)
        assert first != second

    async def test_on_premise_fingerprint_keeps_its_exact_material(self, db_session, monkeypatch):
        monkeypatch.delenv("VERCEL", raising=False)
        monkeypatch.delenv("LICENCE_HOST_ID", raising=False)
        monkeypatch.setattr(licensing, "machine_id", lambda: "machine-1")
        monkeypatch.setattr(licensing.socket, "gethostname", lambda: "hospital-server")
        seed = await licensing.deployment_seed(db_session)
        expected = hashlib.sha256(f"machine-1|hospital-server|{seed}".encode()).hexdigest()
        assert await deployment_fingerprint(db_session) == "sha256:" + expected

    async def test_vercel_fingerprint_survives_a_new_container_hostname(self, db_session, monkeypatch):
        monkeypatch.setenv("VERCEL", "1")
        monkeypatch.setenv("VERCEL_PROJECT_ID", "prj_abc123")
        monkeypatch.setenv("VERCEL_TEAM_ID", "team_xyz")
        monkeypatch.setattr(licensing, "machine_id", lambda: "")
        monkeypatch.setattr(licensing.socket, "gethostname", lambda: "deploy-1")
        first = await deployment_fingerprint(db_session)
        monkeypatch.setattr(licensing.socket, "gethostname", lambda: "deploy-2")
        second = await deployment_fingerprint(db_session)
        assert first == second
        assert licensing.host_identity()[0] == "vercel"

    async def test_vercel_fingerprints_differ_between_projects(self, db_session, monkeypatch):
        monkeypatch.setenv("VERCEL", "1")
        monkeypatch.setenv("VERCEL_PROJECT_ID", "prj_one")
        monkeypatch.delenv("VERCEL_TEAM_ID", raising=False)
        first = await deployment_fingerprint(db_session)
        monkeypatch.setenv("VERCEL_PROJECT_ID", "prj_two")
        second = await deployment_fingerprint(db_session)
        assert first != second

    async def test_host_id_override_beats_every_platform(self, db_session, monkeypatch):
        monkeypatch.setenv("VERCEL", "1")
        monkeypatch.setenv("VERCEL_PROJECT_ID", "prj_abc123")
        monkeypatch.setenv("LICENCE_HOST_ID", "customer-acme-01")
        platform, identity = licensing.host_identity()
        assert platform == "custom"
        assert identity == "custom:customer-acme-01"
        monkeypatch.setattr(licensing.socket, "gethostname", lambda: "other")
        assert await deployment_fingerprint(db_session) == await deployment_fingerprint(db_session)

    async def test_hosted_licence_verifies_end_to_end(self, db_session, tmp_path, monkeypatch):
        monkeypatch.setenv("VERCEL", "1")
        monkeypatch.setenv("VERCEL_PROJECT_ID", "prj_abc123")
        monkeypatch.setattr(licensing, "machine_id", lambda: "")
        key = Ed25519PrivateKey.generate()
        fingerprint = await deployment_fingerprint(db_session)
        path, _ = write_licence(tmp_path, key, fingerprint)
        settings = make_settings(licence_file=str(path), licence_public_key=public_key_to_base64(key))
        monkeypatch.setattr(licensing.socket, "gethostname", lambda: "a-brand-new-container")
        result = await licensing.check(db_session, settings=settings, required=True)
        assert result.state == STATE_VALID
        assert result.allowed is True

    async def test_vercel_without_project_id_falls_back_and_says_so(self, monkeypatch):
        monkeypatch.setenv("VERCEL", "1")
        monkeypatch.delenv("VERCEL_PROJECT_ID", raising=False)
        monkeypatch.delenv("LICENCE_HOST_ID", raising=False)
        platform, identity = licensing.host_identity()
        assert platform == "vercel-unidentified"
        assert "|" in identity


class TestSignature:
    def test_valid_signature_returns_payload(self, tmp_path):
        key = Ed25519PrivateKey.generate()
        _, payload = write_licence(tmp_path, key, "sha256:abc")
        envelope = json.loads((tmp_path / "test.licence").read_text(encoding="utf-8"))
        verified = verify_envelope(envelope, public_key_to_base64(key), make_settings())
        assert verified["licence_id"] == payload["licence_id"]

    def test_tampered_payload_is_rejected(self, tmp_path):
        key = Ed25519PrivateKey.generate()
        write_licence(tmp_path, key, "sha256:abc")
        envelope = json.loads((tmp_path / "test.licence").read_text(encoding="utf-8"))
        envelope["payload"]["beds"] = 5000
        result = verify_envelope(envelope, public_key_to_base64(key), make_settings())
        assert result.state == STATE_INVALID_SIGNATURE
        assert result.allowed is False

    def test_wrong_key_is_rejected(self, tmp_path):
        key = Ed25519PrivateKey.generate()
        other = Ed25519PrivateKey.generate()
        write_licence(tmp_path, key, "sha256:abc")
        envelope = json.loads((tmp_path / "test.licence").read_text(encoding="utf-8"))
        result = verify_envelope(envelope, public_key_to_base64(other), make_settings())
        assert result.state == STATE_INVALID_SIGNATURE

    def test_missing_field_refuses_to_sign(self):
        key = Ed25519PrivateKey.generate()
        with pytest.raises(ValueError):
            sign_payload({"licence_id": "x"}, key)


class TestEvaluation:
    def test_valid_licence(self):
        payload = make_payload("sha256:abc")
        result = evaluate(payload, fingerprint="sha256:abc", settings=make_settings(), today=date(2026, 6, 1))
        assert result.state == STATE_VALID
        assert result.allowed is True
        assert result.days_remaining == 214

    def test_wrong_fingerprint_refused(self):
        payload = make_payload("sha256:abc")
        result = evaluate(payload, fingerprint="sha256:other", settings=make_settings(), today=date(2026, 6, 1))
        assert result.state == STATE_FINGERPRINT_MISMATCH
        assert result.allowed is False

    def test_expired_inside_grace_is_allowed(self):
        payload = make_payload("sha256:abc", expires_at="2026-01-01")
        result = evaluate(payload, fingerprint="sha256:abc", settings=make_settings(), today=date(2026, 1, 15))
        assert result.state == STATE_GRACE
        assert result.allowed is True
        assert result.in_grace is True

    def test_expired_on_last_grace_day_is_allowed(self):
        payload = make_payload("sha256:abc", expires_at="2026-01-01")
        result = evaluate(payload, fingerprint="sha256:abc", settings=make_settings(), today=date(2026, 1, 31))
        assert result.state == STATE_GRACE
        assert result.allowed is True

    def test_expired_beyond_grace_is_refused(self):
        payload = make_payload("sha256:abc", expires_at="2026-01-01")
        result = evaluate(payload, fingerprint="sha256:abc", settings=make_settings(), today=date(2026, 2, 1))
        assert result.state == STATE_EXPIRED
        assert result.allowed is False

    def test_site_limit_is_enforced(self):
        payload = make_payload("sha256:abc", sites=1)
        result = evaluate(payload, fingerprint="sha256:abc", settings=make_settings(), today=date(2026, 6, 1), sites_in_use=2)
        assert result.state == STATE_SITE_LIMIT
        assert result.allowed is False

    def test_messages_are_bilingual(self):
        payload = make_payload("sha256:abc", expires_at="2026-01-01")
        result = evaluate(payload, fingerprint="sha256:abc", settings=make_settings(), today=date(2026, 6, 1))
        assert result.message_ar
        assert result.message_en
        assert result.message_ar != result.message_en


class TestCheck:
    async def test_unlicensed_outside_enforcement(self, db_session):
        settings = make_settings(licence_enforce=False, environment="development")
        result = await licensing.check(db_session, settings=settings, required=False)
        assert result.state == STATE_UNLICENSED
        assert result.allowed is True

    async def test_missing_file_is_refused_when_required(self, db_session, tmp_path):
        settings = make_settings(licence_file=str(tmp_path / "absent.licence"))
        result = await licensing.check(db_session, settings=settings, required=True)
        assert result.state == STATE_MISSING
        assert result.allowed is False

    async def test_missing_file_reports_but_does_not_block_when_not_enforced(self, db_session, tmp_path):
        settings = make_settings(licence_enforce=False, environment="development",
                                 licence_file=str(tmp_path / "absent.licence"))
        result = await licensing.check(db_session, settings=settings, required=False)
        assert result.state == STATE_MISSING
        assert result.allowed is True

    async def test_valid_file_is_allowed_and_audited(self, db_session, tmp_path):
        key = Ed25519PrivateKey.generate()
        fingerprint = await deployment_fingerprint(db_session)
        path, _ = write_licence(tmp_path, key, fingerprint)
        settings = make_settings(licence_file=str(path), licence_public_key=public_key_to_base64(key))
        result = await licensing.check(db_session, settings=settings, required=True)
        assert result.state == STATE_VALID
        assert result.allowed is True

        audit = await db_session.execute(select(AuditEvent).where(AuditEvent.action == "licence.check"))
        assert audit.scalars().first() is not None

    async def test_licence_bound_to_another_machine_is_refused(self, db_session, tmp_path):
        key = Ed25519PrivateKey.generate()
        path, _ = write_licence(tmp_path, key, "sha256:someone-elses-server")
        settings = make_settings(licence_file=str(path), licence_public_key=public_key_to_base64(key))
        result = await licensing.check(db_session, settings=settings, required=True)
        assert result.state == STATE_FINGERPRINT_MISMATCH
        assert result.allowed is False

    async def test_site_limit_counts_the_hospitals_in_the_database(self, db_session, tmp_path):
        from app.models.medical import Hospital

        key = Ed25519PrivateKey.generate()
        fingerprint = await deployment_fingerprint(db_session)
        path, _ = write_licence(tmp_path, key, fingerprint, sites=1)
        db_session.add_all([Hospital(name="Site One"), Hospital(name="Site Two")])
        await db_session.flush()
        settings = make_settings(licence_file=str(path), licence_public_key=public_key_to_base64(key))
        result = await licensing.check(db_session, settings=settings, required=True)
        assert result.state == STATE_SITE_LIMIT
        assert result.allowed is False

    async def test_grace_period_applies_to_a_real_file(self, db_session, tmp_path):
        key = Ed25519PrivateKey.generate()
        fingerprint = await deployment_fingerprint(db_session)
        expired = (date.today() - timedelta(days=5)).isoformat()
        path, _ = write_licence(tmp_path, key, fingerprint, issued_at="2025-01-01", expires_at=expired)
        settings = make_settings(licence_file=str(path), licence_public_key=public_key_to_base64(key))
        result = await licensing.check(db_session, settings=settings, required=True)
        assert result.state == STATE_GRACE
        assert result.allowed is True
        assert result.in_grace is True


class TestEnforcementToggle:
    """LICENCE_ENFORCE is tri-state: unset follows the environment, explicit wins."""

    def test_production_enforces_when_unset(self):
        settings = SimpleNamespace(licence_enforce=None, environment="production")
        assert licensing.enforcement_enabled(settings) is True

    def test_development_does_not_enforce_when_unset(self):
        settings = SimpleNamespace(licence_enforce=None, environment="development")
        assert licensing.enforcement_enabled(settings) is False

    def test_explicit_false_disables_enforcement_in_production(self):
        settings = SimpleNamespace(licence_enforce=False, environment="production")
        assert licensing.enforcement_enabled(settings) is False

    def test_explicit_true_forces_enforcement_in_development(self):
        settings = SimpleNamespace(licence_enforce=True, environment="development")
        assert licensing.enforcement_enabled(settings) is True


class TestStartup:
    async def test_startup_refuses_without_a_licence(self, test_engine, tmp_path):
        factory = async_sessionmaker(test_engine, expire_on_commit=False)
        settings = make_settings(licence_file=str(tmp_path / "absent.licence"))
        with pytest.raises(LicenceError) as exc:
            await licensing.verify_at_startup(factory, settings=settings)
        assert exc.value.check.state == STATE_MISSING
        assert "بصمة" in exc.value.check.message_ar

    async def test_startup_allows_when_enforcement_is_off(self, test_engine):
        factory = async_sessionmaker(test_engine, expire_on_commit=False)
        settings = make_settings(licence_enforce=False, environment="development")
        result = await licensing.verify_at_startup(factory, settings=settings)
        assert result.allowed is True


class TestCli:
    @staticmethod
    def load_cli():
        spec = importlib.util.spec_from_file_location("licence_cli", CLI_PATH)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_issue_then_verify(self, tmp_path, capsys):
        cli = self.load_cli()
        private_key = tmp_path / "licence-key.pem"
        public_key_out = tmp_path / "public.b64"
        licence_path = tmp_path / "customer.licence"

        assert cli.main(["keygen", "--private-key", str(private_key), "--public-key-out", str(public_key_out)]) == 0
        public_key = public_key_out.read_text(encoding="utf-8").strip()

        assert cli.main([
            "issue", "--private-key", str(private_key),
            "--customer", "Al Salama Group", "--hospital", "Al Salama Alexandria",
            "--edition", "institutional", "--beds", "200", "--sites", "1", "--years", "1",
            "--fingerprint", "sha256:abc123", "--out", str(licence_path),
        ]) == 0
        payload = json.loads(licence_path.read_text(encoding="utf-8"))["payload"]
        assert payload["customer"] == "Al Salama Group"
        assert payload["sites"] == 1

        assert cli.main(["verify", "--public-key", public_key, "--licence", str(licence_path)]) == 0
        # A different deployment must fail the binding check.
        assert cli.main([
            "verify", "--public-key", public_key, "--licence", str(licence_path),
            "--fingerprint", "sha256:somewhere-else",
        ]) == 1
