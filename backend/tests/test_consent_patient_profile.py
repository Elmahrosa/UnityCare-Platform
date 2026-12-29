"""Consent for a patient profile that has no login (migration 006)."""
import uuid

import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.consent import Consent, ConsentPurpose
from app.models.patient import Patient
from app.models.user import User
from app.services.consent import ConsentService


@pytest_asyncio.fixture
async def unlinked_patient(db_session: AsyncSession, test_hospital) -> Patient:
    """A FHIR patient profile with no login user."""
    patient = Patient(
        id=uuid.uuid4(),
        fhir_id=str(uuid.uuid4()),
        user_id=None,
        hospital_id=test_hospital.id,
        fhir_resource={"resourceType": "Patient", "id": str(uuid.uuid4())},
    )
    db_session.add(patient)
    await db_session.flush()
    return patient


class TestConsentPatientProfile:
    async def test_create_consent_for_profile_without_login(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
        unlinked_patient: Patient,
        test_provider: User,
        provider_headers: dict,
    ):
        payload = {
            "patient_id": str(test_provider.id),
            "patient_profile_id": str(unlinked_patient.id),
            "purpose": "treatment",
            "jurisdiction": "US",
            "consent_data": {"filed_for": "patient_without_login"},
        }
        resp = await client.post("/api/v1/consent", json=payload, headers=provider_headers)
        assert resp.status_code == 403
        assert resp.json()["detail"]["reason"] == "patient_only"

        consent = await ConsentService(db_session).create_consent(
            patient_id=test_provider.id,
            patient_profile_id=unlinked_patient.id,
            purpose=ConsentPurpose.TREATMENT,
            jurisdiction="US",
            consent_data={"filed_for": "patient_without_login"},
        )
        assert consent.patient_id == test_provider.id
        assert consent.patient_profile_id == unlinked_patient.id
        assert consent.status == "active"
        assert consent.version == 1
        assert consent.signature_hash is not None

        stored = await db_session.get(Consent, consent.id)
        assert stored.patient_profile_id == unlinked_patient.id
        versions = await ConsentService(db_session).get_consent_versions(consent.id)
        assert versions[0].snapshot["patient_profile_id"] == str(unlinked_patient.id)

        # Old-way read-by-user endpoint does not break on profile-linked consents.
        listed = await client.get(f"/api/v1/consent/patient/{test_provider.id}", headers=provider_headers)
        assert listed.status_code == 200
        assert any(item["id"] == str(consent.id) for item in listed.json())

    async def test_unknown_profile_is_rejected(
        self,
        client: AsyncClient,
        test_user: User,
        test_patient: Patient,
        auth_headers: dict,
    ):
        resp = await client.post(
            "/api/v1/consent",
            json={
                "patient_id": str(test_user.id),
                "patient_profile_id": str(uuid.uuid4()),
                "purpose": "treatment",
            },
            headers=auth_headers,
        )
        assert resp.status_code == 404
        assert resp.json()["detail"] == "Patient profile not found"

    async def test_patient_cannot_file_for_another_patients_profile(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
        unlinked_patient: Patient,
        test_user: User,
        test_patient: Patient,
        auth_headers: dict,
    ):
        resp = await client.post(
            "/api/v1/consent",
            json={
                "patient_id": str(test_user.id),
                "patient_profile_id": str(unlinked_patient.id),
                "purpose": "treatment",
            },
            headers=auth_headers,
        )
        assert resp.status_code == 403
        assert resp.json()["detail"] == "Cannot create consent for another patient"

    def test_foreign_key_contract(self):
        """patient_id stays NOT NULL -> users.id CASCADE; profile link is nullable -> patients.id SET NULL."""
        cols = Consent.__table__.columns
        assert cols["patient_id"].nullable is False
        assert cols["patient_profile_id"].nullable is True

        fks = {fk.parent.name: fk for fk in Consent.__table__.foreign_keys}
        assert fks["patient_id"].target_fullname == "users.id"
        assert fks["patient_id"].ondelete == "CASCADE"
        assert fks["patient_profile_id"].target_fullname == "patients.id"
        assert fks["patient_profile_id"].ondelete == "SET NULL"

    async def test_old_way_consent_still_behaves(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
        test_user: User,
        test_patient: Patient,
        provider_headers: dict,
        auth_headers: dict,
    ):
        service = ConsentService(db_session)
        consent = await service.create_consent(
            patient_id=test_user.id,
            purpose=ConsentPurpose.TREATMENT,
        )
        assert consent.patient_id == test_user.id
        assert consent.patient_profile_id is None

        resp = await client.get(f"/api/v1/consent/{consent.id}", headers=provider_headers)
        assert resp.status_code == 200
        assert resp.json()["patient_profile_id"] is None

        revoked = await client.post(f"/api/v1/consent/{consent.id}/revoke", headers=auth_headers)
        assert revoked.status_code == 200
        assert revoked.json()["status"] == "revoked"
        assert revoked.json()["version"] == 2
