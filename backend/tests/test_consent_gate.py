"""Consent enforcement on clinical read paths (services/consent_gate.py)."""

from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.consent import ConsentPurpose
from app.models.user import User
from app.services.consent import ConsentService
from app.services.consent_gate import (
    BASIS_IMPLIED_TREATMENT,
    BASIS_SELF,
    ConsentDecision,
    decide,
    parse_purpose,
)
from app.services.medical import MedicalService

DATA_SHARING = {"X-Consent-Purpose": "data_sharing"}


@pytest.fixture(autouse=True)
async def _clean_committed_rows(test_engine):
    """A consent denial is audited in its own committed transaction, because the
    request is about to fail and the dependency teardown would roll the entry
    back. That commit steps outside the per-test savepoint the other suites rely
    on, so rows written here are removed afterwards."""
    yield
    from app.database import Base

    async with test_engine.begin() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            await conn.execute(table.delete())


async def _record(db_session: AsyncSession, patient: User, hospital_id):
    return await MedicalService(db_session).create_medical_record(
        patient_id=patient.id,
        hospital_id=hospital_id,
        record_type="note",
        title="Consultation",
        description="Follow-up visit",
    )


class TestDecisionFunction:
    def test_treatment_without_record_is_implied(self, test_provider: User, test_user: User):
        decision = decide(test_provider, test_user.id, ConsentPurpose.TREATMENT, None)
        assert decision.allowed is True
        assert decision.basis == BASIS_IMPLIED_TREATMENT

    def test_data_sharing_without_record_is_refused(self, test_provider: User, test_user: User):
        decision = decide(test_provider, test_user.id, ConsentPurpose.DATA_SHARING, None)
        assert decision.allowed is False
        assert decision.reason == "missing"

    def test_patient_reading_self_is_allowed(self, test_user: User):
        decision = decide(test_user, test_user.id, ConsentPurpose.RESEARCH, None)
        assert decision.allowed is True
        assert decision.basis == BASIS_SELF

    def test_unlinked_record_has_no_subject(self, test_provider: User):
        decision = decide(test_provider, None, ConsentPurpose.DATA_SHARING, None)
        assert decision.allowed is True

    def test_unknown_purpose_is_rejected(self):
        with pytest.raises(Exception) as exc:
            parse_purpose("marketing")
        assert getattr(exc.value, "status_code", None) == 422

    def test_decision_is_immutable(self, test_provider: User, test_user: User):
        decision: ConsentDecision = decide(test_provider, test_user.id, ConsentPurpose.TREATMENT, None)
        with pytest.raises(FrozenInstanceError):
            decision.allowed = False  # type: ignore[misc]


class TestClinicalReads:
    async def test_treatment_read_allowed_without_record(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User, provider_headers: dict
    ):
        record = await _record(db_session, test_user, test_user.hospital_id)
        resp = await client.get(f"/api/v1/records/{record.id}", headers=provider_headers)
        assert resp.status_code == 200
        assert resp.json()["title"] == "Consultation"

    async def test_data_sharing_read_refused_without_consent(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User, provider_headers: dict
    ):
        record = await _record(db_session, test_user, test_user.hospital_id)
        resp = await client.get(f"/api/v1/records/{record.id}", headers={**provider_headers, **DATA_SHARING})
        assert resp.status_code == 403
        assert resp.json()["detail"]["reason"] == "missing"
        assert resp.json()["detail"]["error"] == "consent_required"
        assert "Consultation" not in resp.text

    async def test_data_sharing_read_allowed_with_active_consent(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User, provider_headers: dict
    ):
        record = await _record(db_session, test_user, test_user.hospital_id)
        await ConsentService(db_session).create_consent(
            patient_id=test_user.id, purpose=ConsentPurpose.DATA_SHARING
        )
        resp = await client.get(f"/api/v1/records/{record.id}", headers={**provider_headers, **DATA_SHARING})
        assert resp.status_code == 200

    async def test_revoked_consent_refused(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User, provider_headers: dict
    ):
        record = await _record(db_session, test_user, test_user.hospital_id)
        service = ConsentService(db_session)
        consent = await service.create_consent(patient_id=test_user.id, purpose=ConsentPurpose.DATA_SHARING)
        await service.revoke_consent(consent.id)
        resp = await client.get(f"/api/v1/records/{record.id}", headers={**provider_headers, **DATA_SHARING})
        assert resp.status_code == 403
        assert resp.json()["detail"]["reason"] == "revoked"

    async def test_expired_consent_refused(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User, provider_headers: dict
    ):
        record = await _record(db_session, test_user, test_user.hospital_id)
        await ConsentService(db_session).create_consent(
            patient_id=test_user.id,
            purpose=ConsentPurpose.DATA_SHARING,
            expires_at=datetime.now(UTC) - timedelta(days=1),
        )
        resp = await client.get(f"/api/v1/records/{record.id}", headers={**provider_headers, **DATA_SHARING})
        assert resp.status_code == 403
        assert resp.json()["detail"]["reason"] == "expired"

    async def test_patient_reads_own_record_under_any_purpose(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User, test_patient, auth_headers: dict
    ):
        record = await _record(db_session, test_user, test_user.hospital_id)
        resp = await client.get(f"/api/v1/records/{record.id}", headers={**auth_headers, **DATA_SHARING})
        assert resp.status_code == 200

    async def test_unknown_purpose_header_rejected(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User, provider_headers: dict
    ):
        record = await _record(db_session, test_user, test_user.hospital_id)
        resp = await client.get(
            f"/api/v1/records/{record.id}",
            headers={**provider_headers, "X-Consent-Purpose": "marketing"},
        )
        assert resp.status_code == 422

    async def test_patient_search_filters_without_consent(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User, test_patient, provider_headers: dict
    ):
        resp = await client.get("/api/v1/fhir/Patient", headers={**provider_headers, **DATA_SHARING})
        assert resp.status_code == 200
        assert resp.json() == []

        await ConsentService(db_session).create_consent(
            patient_id=test_user.id, purpose=ConsentPurpose.DATA_SHARING
        )
        resp = await client.get("/api/v1/fhir/Patient", headers={**provider_headers, **DATA_SHARING})
        assert resp.status_code == 200
        assert len(resp.json()) == 1

    async def test_denial_is_audited(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User, provider_headers: dict
    ):
        from sqlalchemy import select

        from app.models.audit import AuditEvent

        record = await _record(db_session, test_user, test_user.hospital_id)
        await client.get(f"/api/v1/records/{record.id}", headers={**provider_headers, **DATA_SHARING})
        result = await db_session.execute(select(AuditEvent).where(AuditEvent.action == "consent.denied"))
        assert result.scalars().first() is not None
