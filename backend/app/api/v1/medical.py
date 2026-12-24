import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.middleware.access_control import get_hospital_scope, get_patient_scope
from app.middleware.auth import require_role
from app.models.consent import ConsentPurpose
from app.models.user import User, UserRole
from app.schemas.medical import (
    AppointmentCreate,
    AppointmentResponse,
    AppointmentUpdate,
    IcdCodeCreate,
    IcdCodeResponse,
    MedicalRecordCreate,
    MedicalRecordResponse,
    VitalSignsCreate,
    VitalSignsResponse,
)
from app.services.audit import AuditService
from app.services.consent_gate import consent_purpose, require_consent
from app.services.medical import AppointmentConflictError, MedicalService

router = APIRouter(tags=["Medical"])
HospitalScope = Annotated[uuid.UUID | None, Depends(get_hospital_scope)]
STAFF = (UserRole.ADMIN, UserRole.HOSPITAL_ADMIN, UserRole.SUPER_ADMIN, UserRole.PROVIDER, UserRole.DOCTOR, UserRole.NURSE)
CLINICAL_READ = (*STAFF, UserRole.PATIENT)


@router.get("/iot/{user_id}/vitals", response_model=VitalSignsResponse | None)
async def get_latest_vitals(user_id: uuid.UUID, db: AsyncSession = Depends(get_db), current_user: User = Depends(require_role(*CLINICAL_READ)), patient_scope: uuid.UUID | None = Depends(get_patient_scope), hospital_id: HospitalScope = None, purpose: ConsentPurpose = Depends(consent_purpose)):
    if patient_scope and user_id != patient_scope:
        raise HTTPException(status_code=403, detail="Access denied")
    await require_consent(db, patient_user_id=user_id, purpose=purpose, actor=current_user, resource_type="vitals", resource_id=str(user_id))
    return await MedicalService(db).get_latest_vitals(user_id, hospital_id)


@router.get("/iot/{user_id}/vitals/history", response_model=list[VitalSignsResponse])
async def get_vitals_history(user_id: uuid.UUID, limit: int = Query(20, ge=1, le=100), db: AsyncSession = Depends(get_db), current_user: User = Depends(require_role(*CLINICAL_READ)), patient_scope: uuid.UUID | None = Depends(get_patient_scope), hospital_id: HospitalScope = None, purpose: ConsentPurpose = Depends(consent_purpose)):
    if patient_scope and user_id != patient_scope:
        raise HTTPException(status_code=403, detail="Access denied")
    await require_consent(db, patient_user_id=user_id, purpose=purpose, actor=current_user, resource_type="vitals", resource_id=str(user_id))
    return await MedicalService(db).get_vitals_history(user_id, limit=limit, hospital_id=hospital_id)


@router.post("/iot/{user_id}/vitals", response_model=VitalSignsResponse, status_code=201)
async def record_vitals(user_id: uuid.UUID, data: VitalSignsCreate, db: AsyncSession = Depends(get_db), current_user: User = Depends(require_role(*STAFF)), hospital_id: HospitalScope = None):
    vitals = await MedicalService(db).create_vitals(user_id=user_id, hospital_id=hospital_id, **data.model_dump())
    await AuditService(db).log_event("vitals.recorded", "vitals", resource_id=str(vitals.id), actor_id=current_user.id)
    return vitals


@router.post("/appointments", response_model=AppointmentResponse, status_code=201)
async def create_appointment(data: AppointmentCreate, db: AsyncSession = Depends(get_db), current_user: User = Depends(require_role(*STAFF)), hospital_id: HospitalScope = None):
    try:
        apt = await MedicalService(db).create_appointment(**data.model_dump(), hospital_id=hospital_id)
    except AppointmentConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await AuditService(db).log_event("appointment.created", "appointment", resource_id=str(apt.id), actor_id=current_user.id)
    return apt


@router.get("/appointments/{appointment_id}", response_model=AppointmentResponse)
async def get_appointment(appointment_id: uuid.UUID, db: AsyncSession = Depends(get_db), current_user: User = Depends(require_role(*CLINICAL_READ)), patient_scope: uuid.UUID | None = Depends(get_patient_scope), hospital_id: HospitalScope = None, purpose: ConsentPurpose = Depends(consent_purpose)):
    apt = await MedicalService(db).get_appointment(appointment_id, hospital_id)
    if not apt or patient_scope and apt.patient_id != patient_scope:
        raise HTTPException(status_code=404, detail="Appointment not found")
    await require_consent(db, patient_user_id=apt.patient_id, purpose=purpose, actor=current_user, resource_type="appointment", resource_id=str(apt.id))
    return apt


@router.patch("/appointments/{appointment_id}", response_model=AppointmentResponse)
async def update_appointment(appointment_id: uuid.UUID, data: AppointmentUpdate, db: AsyncSession = Depends(get_db), current_user: User = Depends(require_role(*STAFF)), hospital_id: HospitalScope = None):
    try:
        apt = await MedicalService(db).update_appointment(appointment_id, hospital_id=hospital_id, **data.model_dump(exclude_none=True))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not apt:
        raise HTTPException(status_code=404, detail="Appointment not found")
    await AuditService(db).log_event("appointment.updated", "appointment", resource_id=str(apt.id), actor_id=current_user.id)
    return apt


@router.get("/appointments/doctor/{doctor_id}", response_model=list[AppointmentResponse])
async def get_doctor_appointments(doctor_id: uuid.UUID, skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200), db: AsyncSession = Depends(get_db), current_user: User = Depends(require_role(*STAFF)), hospital_id: HospitalScope = None):
    return await MedicalService(db).get_appointments_by_doctor(doctor_id, skip, limit, hospital_id)


@router.get("/appointments/patient/{patient_id}", response_model=list[AppointmentResponse])
async def get_patient_appointments(patient_id: uuid.UUID, skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200), db: AsyncSession = Depends(get_db), current_user: User = Depends(require_role(*CLINICAL_READ)), patient_scope: uuid.UUID | None = Depends(get_patient_scope), hospital_id: HospitalScope = None, purpose: ConsentPurpose = Depends(consent_purpose)):
    if patient_scope and patient_id != patient_scope:
        raise HTTPException(status_code=403, detail="Access denied")
    await require_consent(db, patient_user_id=patient_id, purpose=purpose, actor=current_user, resource_type="appointment", resource_id=str(patient_id))
    return await MedicalService(db).get_appointments_by_patient(patient_id, skip, limit, hospital_id)


@router.delete("/appointments/{appointment_id}", status_code=204)
async def delete_appointment(appointment_id: uuid.UUID, db: AsyncSession = Depends(get_db), current_user: User = Depends(require_role(UserRole.ADMIN, UserRole.HOSPITAL_ADMIN, UserRole.SUPER_ADMIN)), hospital_id: HospitalScope = None):
    if not await MedicalService(db).delete_appointment(appointment_id, hospital_id):
        raise HTTPException(status_code=404, detail="Appointment not found")
    await AuditService(db).log_event("appointment.deleted", "appointment", resource_id=str(appointment_id), actor_id=current_user.id)


@router.post("/records", response_model=MedicalRecordResponse, status_code=201)
async def create_medical_record(data: MedicalRecordCreate, db: AsyncSession = Depends(get_db), current_user: User = Depends(require_role(*STAFF)), hospital_id: HospitalScope = None):
    if hospital_id is None:
        raise HTTPException(status_code=403, detail="Hospital assignment required")
    record = await MedicalService(db).create_medical_record(**data.model_dump(), hospital_id=hospital_id, changed_by=current_user.id)
    await AuditService(db).log_event("record.created", "medical_record", resource_id=str(record.id), actor_id=current_user.id)
    return record


@router.get("/records/{record_id}", response_model=MedicalRecordResponse)
async def get_medical_record(record_id: uuid.UUID, db: AsyncSession = Depends(get_db), current_user: User = Depends(require_role(*CLINICAL_READ)), patient_scope: uuid.UUID | None = Depends(get_patient_scope), hospital_id: HospitalScope = None, purpose: ConsentPurpose = Depends(consent_purpose)):
    record = await MedicalService(db).get_medical_record(record_id, hospital_id)
    if not record or patient_scope and record.patient_id != patient_scope:
        raise HTTPException(status_code=404, detail="Medical record not found")
    await require_consent(db, patient_user_id=record.patient_id, purpose=purpose, actor=current_user, resource_type="medical_record", resource_id=str(record.id))
    await AuditService(db).log_event("record.read", "medical_record", resource_id=str(record.id), actor_id=current_user.id)
    return record


@router.get("/records/patient/{patient_id}", response_model=list[MedicalRecordResponse])
async def get_patient_records(patient_id: uuid.UUID, skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200), db: AsyncSession = Depends(get_db), current_user: User = Depends(require_role(*CLINICAL_READ)), patient_scope: uuid.UUID | None = Depends(get_patient_scope), hospital_id: HospitalScope = None, purpose: ConsentPurpose = Depends(consent_purpose)):
    if patient_scope and patient_id != patient_scope:
        raise HTTPException(status_code=403, detail="Access denied")
    await require_consent(db, patient_user_id=patient_id, purpose=purpose, actor=current_user, resource_type="medical_record", resource_id=str(patient_id))
    records = await MedicalService(db).get_records_by_patient(patient_id, skip, limit, hospital_id)
    await AuditService(db).log_event("record.list_read", "medical_record", actor_id=current_user.id, details={"patient_id": str(patient_id)})
    return records


@router.get("/icd-codes", response_model=list[IcdCodeResponse])
async def search_icd_codes(q: str = Query(..., min_length=1, max_length=80), limit: int = Query(20, ge=1, le=100), db: AsyncSession = Depends(get_db), current_user: User = Depends(require_role(*STAFF)), hospital_id: HospitalScope = None):
    return await MedicalService(db).search_icd_codes(q, limit)


@router.get("/icd-codes/{code}", response_model=IcdCodeResponse)
async def get_icd_code(code: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(require_role(*CLINICAL_READ)), hospital_id: HospitalScope = None):
    item = await MedicalService(db).get_icd_code(code)
    if not item:
        raise HTTPException(status_code=404, detail="ICD-10 code not found")
    return item


@router.post("/icd-codes", response_model=IcdCodeResponse, status_code=201)
async def create_icd_code(data: IcdCodeCreate, db: AsyncSession = Depends(get_db), current_user: User = Depends(require_role(UserRole.ADMIN, UserRole.HOSPITAL_ADMIN, UserRole.SUPER_ADMIN)), hospital_id: HospitalScope = None):
    item = await MedicalService(db).create_icd_code(code=data.code, description=data.description, category=data.category)
    await AuditService(db).log_event("icd_code.created", "icd_code", resource_id=item.code, actor_id=current_user.id)
    return item
