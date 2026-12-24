import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.middleware.access_control import get_hospital_scope, get_patient_scope
from app.middleware.auth import require_role
from app.models.consent import ConsentPurpose
from app.models.user import User, UserRole
from app.schemas.patient import PatientCreate, PatientResponse
from app.services.audit import AuditService
from app.services.consent_gate import consent_purpose, filter_permitted, require_consent
from app.services.fhir import FHIRService

router = APIRouter(prefix="/fhir/Patient", tags=["FHIR Patient"])
HospitalScope = Annotated[uuid.UUID | None, Depends(get_hospital_scope)]


@router.get("", response_model=list[PatientResponse])
async def search_patients(skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100), db: AsyncSession = Depends(get_db), current_user: User = Depends(require_role(UserRole.ADMIN, UserRole.HOSPITAL_ADMIN, UserRole.SUPER_ADMIN, UserRole.PROVIDER, UserRole.DOCTOR, UserRole.NURSE, UserRole.PATIENT)), patient_scope: uuid.UUID | None = Depends(get_patient_scope), hospital_id: HospitalScope = None, purpose: ConsentPurpose = Depends(consent_purpose)):
    patients = await FHIRService(db).search_patients(skip=skip, limit=limit, user_id=patient_scope, hospital_id=hospital_id)
    # Consent filters a list rather than failing it: a caller searching for a
    # patient must not learn that a record exists and is blocked.
    permitted = await filter_permitted(db, patient_user_ids=[patient.user_id for patient in patients], purpose=purpose, actor=current_user)
    return [patient for patient in patients if patient.user_id is None or patient.user_id in permitted]


@router.get("/{fhir_id}", response_model=PatientResponse)
async def get_patient(fhir_id: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(require_role(UserRole.ADMIN, UserRole.HOSPITAL_ADMIN, UserRole.SUPER_ADMIN, UserRole.PROVIDER, UserRole.DOCTOR, UserRole.NURSE, UserRole.PATIENT)), patient_scope: uuid.UUID | None = Depends(get_patient_scope), hospital_id: HospitalScope = None, purpose: ConsentPurpose = Depends(consent_purpose)):
    patient = await FHIRService(db).get_patient(fhir_id, hospital_id=hospital_id)
    if not patient or (patient_scope and patient.user_id != patient_scope):
        raise HTTPException(status_code=404, detail="Patient not found")
    await require_consent(db, patient_user_id=patient.user_id, purpose=purpose, actor=current_user, resource_type="patient", resource_id=fhir_id)
    return patient


@router.post("", response_model=PatientResponse, status_code=status.HTTP_201_CREATED)
async def create_patient(data: PatientCreate, db: AsyncSession = Depends(get_db), current_user: User = Depends(require_role(UserRole.ADMIN, UserRole.HOSPITAL_ADMIN, UserRole.SUPER_ADMIN, UserRole.PROVIDER, UserRole.DOCTOR, UserRole.NURSE)), hospital_id: HospitalScope = None):
    if hospital_id is None:
        raise HTTPException(status_code=403, detail="Hospital assignment required")
    patient = await FHIRService(db).create_patient(data.fhir_resource, hospital_id=hospital_id)
    await AuditService(db).log_event("patient.created", "patient", resource_id=patient.fhir_id, actor_id=current_user.id)
    return patient


@router.put("/{fhir_id}", response_model=PatientResponse)
async def update_patient(fhir_id: str, data: PatientCreate, db: AsyncSession = Depends(get_db), current_user: User = Depends(require_role(UserRole.ADMIN, UserRole.HOSPITAL_ADMIN, UserRole.SUPER_ADMIN, UserRole.PROVIDER, UserRole.DOCTOR, UserRole.NURSE)), hospital_id: HospitalScope = None):
    patient = await FHIRService(db).update_patient(fhir_id, data.fhir_resource, hospital_id=hospital_id)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")
    await AuditService(db).log_event("patient.updated", "patient", resource_id=fhir_id, actor_id=current_user.id)
    return patient


@router.delete("/{fhir_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_patient(fhir_id: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(require_role(UserRole.ADMIN, UserRole.HOSPITAL_ADMIN, UserRole.SUPER_ADMIN)), hospital_id: HospitalScope = None):
    if not await FHIRService(db).delete_patient(fhir_id, hospital_id=hospital_id):
        raise HTTPException(status_code=404, detail="Patient not found")
    await AuditService(db).log_event("patient.deleted", "patient", resource_id=fhir_id, actor_id=current_user.id)
