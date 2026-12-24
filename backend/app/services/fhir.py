import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from app.models.patient import Patient
from app.utils.encryption import transform_phi_fields


class FHIRService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create_patient(self, fhir_resource: dict, user_id=None, hospital_id=None) -> Patient:
        fhir_id = fhir_resource.get("id", str(uuid.uuid4()))
        patient = Patient(fhir_id=fhir_id, user_id=user_id, hospital_id=hospital_id, fhir_resource=transform_phi_fields(fhir_resource))
        self.db.add(patient)
        await self.db.flush()
        # Decrypt for the response without marking the row dirty. Assigning the
        # decrypted dict back onto the ORM attribute would be flushed on commit
        # and would store the record in clear text.
        set_committed_value(patient, "fhir_resource", transform_phi_fields(patient.fhir_resource, decrypt=True))
        return patient

    async def get_patient(self, fhir_id: str, hospital_id=None) -> Patient | None:
        stmt = select(Patient).where(Patient.fhir_id == fhir_id, Patient.is_active.is_(True))
        if hospital_id is not None:
            stmt = stmt.where(Patient.hospital_id == hospital_id)
        result = await self.db.execute(stmt)
        patient = result.scalar_one_or_none()
        if patient:
            set_committed_value(patient, "fhir_resource", transform_phi_fields(patient.fhir_resource, decrypt=True))
        return patient

    async def get_patient_by_uuid(self, patient_id: uuid.UUID, hospital_id=None) -> Patient | None:
        stmt = select(Patient).where(Patient.id == patient_id, Patient.is_active.is_(True))
        if hospital_id is not None:
            stmt = stmt.where(Patient.hospital_id == hospital_id)
        result = await self.db.execute(stmt)
        patient = result.scalar_one_or_none()
        if patient:
            patient.fhir_resource = transform_phi_fields(patient.fhir_resource, decrypt=True)
        return patient

    async def update_patient(self, fhir_id: str, fhir_resource: dict, hospital_id=None) -> Patient | None:
        patient = await self.get_patient(fhir_id, hospital_id)
        if not patient:
            return None
        patient.fhir_resource = transform_phi_fields(fhir_resource)
        patient.version_id += 1
        await self.db.flush()
        set_committed_value(patient, "fhir_resource", transform_phi_fields(patient.fhir_resource, decrypt=True))
        return patient

    async def delete_patient(self, fhir_id: str, hospital_id=None) -> bool:
        patient = await self.get_patient(fhir_id, hospital_id)
        if not patient:
            return False
        patient.is_active = False
        await self.db.flush()
        return True

    async def search_patients(self, skip=0, limit=20, user_id=None, hospital_id=None):
        stmt = select(Patient).where(Patient.is_active.is_(True))
        if user_id:
            stmt = stmt.where(Patient.user_id == user_id)
        if hospital_id is not None:
            stmt = stmt.where(Patient.hospital_id == hospital_id)
        result = await self.db.execute(stmt.offset(skip).limit(limit))
        patients = list(result.scalars().all())
        for patient in patients:
            set_committed_value(patient, "fhir_resource", transform_phi_fields(patient.fhir_resource, decrypt=True))
        return patients
