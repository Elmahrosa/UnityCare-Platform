import uuid
from datetime import UTC, datetime

from sqlalchemy import desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.consent import Consent, ConsentPurpose, ConsentStatus, ConsentVersion
from app.models.patient import Patient
from app.services.audit import AuditService
from app.utils.hashing import compute_consent_hash


class ConsentService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.audit = AuditService(db)

    async def create_consent(
        self,
        patient_id: uuid.UUID,
        purpose: ConsentPurpose,
        jurisdiction: str = "US",
        expires_at: datetime | None = None,
        consent_data: dict | None = None,
        granted_by: uuid.UUID | None = None,
        patient_profile_id: uuid.UUID | None = None,
        hospital_id: uuid.UUID | None = None,
        actor_role: str = "unknown",
    ) -> Consent:
        consent = Consent(
            patient_id=patient_id,
            patient_profile_id=patient_profile_id,
            purpose=purpose,
            jurisdiction=jurisdiction,
            expires_at=expires_at,
            consent_data=consent_data or {},
            granted_by=granted_by,
        )
        consent.signature_hash = compute_consent_hash(consent_data or {})
        self.db.add(consent)
        await self.db.flush()

        version = ConsentVersion(
            consent_id=consent.id,
            version=1,
            status=ConsentStatus.ACTIVE,
            snapshot={
                "purpose": purpose.value,
                "jurisdiction": jurisdiction,
                "data": consent_data,
                "expires_at": expires_at.isoformat() if expires_at else None,
                "patient_profile_id": str(patient_profile_id) if patient_profile_id else None,
            },
            changed_by=granted_by,
        )
        self.db.add(version)
        await self.db.flush()

        await self.audit.log_event(
            action="consent.created",
            resource_type="consent",
            resource_id=str(consent.id),
            actor_id=granted_by or patient_id,
            actor_role=actor_role,
            hospital_id=hospital_id,
            human_readable_rationale="The patient recorded a consent decision.",
        )
        return consent

    async def get_consent(self, consent_id: uuid.UUID) -> Consent | None:
        result = await self.db.execute(select(Consent).where(Consent.id == consent_id))
        return result.scalar_one_or_none()

    async def get_patient_consents(self, patient_id: uuid.UUID) -> list[Consent]:
        profile_ids = select(Patient.id).where(Patient.user_id == patient_id)
        result = await self.db.execute(
            select(Consent)
            .where(or_(Consent.patient_id == patient_id, Consent.patient_profile_id.in_(profile_ids)))
            .order_by(desc(Consent.created_at))
        )
        return list(result.scalars().all())

    async def revoke_consent(
        self,
        consent_id: uuid.UUID,
        actor_id: uuid.UUID | None = None,
        hospital_id: uuid.UUID | None = None,
        actor_role: str = "unknown",
    ) -> Consent | None:
        consent = await self.get_consent(consent_id)
        if not consent or consent.status == ConsentStatus.REVOKED:
            return None
        old_status = consent.status
        consent.status = ConsentStatus.REVOKED
        consent.version += 1
        await self.db.flush()

        version = ConsentVersion(
            consent_id=consent.id,
            version=consent.version,
            status=ConsentStatus.REVOKED,
            snapshot={
                "purpose": consent.purpose.value,
                "jurisdiction": consent.jurisdiction,
                "previous_status": old_status.value,
                "revoked_at": datetime.now(UTC).isoformat(),
            },
            changed_by=actor_id,
        )
        self.db.add(version)
        await self.db.flush()

        await self.audit.log_event(
            action="consent.revoked",
            resource_type="consent",
            resource_id=str(consent_id),
            actor_id=actor_id,
            actor_role=actor_role,
            hospital_id=hospital_id,
            human_readable_rationale="The patient revoked a consent decision.",
        )
        return consent

    async def get_consent_versions(self, consent_id: uuid.UUID) -> list[ConsentVersion]:
        result = await self.db.execute(
            select(ConsentVersion).where(ConsentVersion.consent_id == consent_id).order_by(desc(ConsentVersion.version))
        )
        return list(result.scalars().all())
