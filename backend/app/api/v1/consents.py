import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.middleware.access_control import get_hospital_scope, get_patient_scope
from app.middleware.auth import get_current_user, require_role
from app.models.patient import Patient
from app.models.user import User, UserRole
from app.schemas.consent import (
    ConsentCreate,
    ConsentResponse,
    ConsentRevoke,
    ConsentVersionResponse,
)
from app.services.consent import ConsentService

router = APIRouter(prefix="/consent", tags=["Consent"])


async def get_consent_hospital_scope(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> uuid.UUID | None:
    """Hospital scope for consent access. Patients are scoped to themselves
    elsewhere, so they resolve to None here and never hit this check."""
    if current_user.role == UserRole.PATIENT:
        return None
    return await get_hospital_scope(current_user, db)


async def _patient_hospital_id(db: AsyncSession, patient_id: uuid.UUID) -> uuid.UUID | None:
    result = await db.execute(select(Patient.hospital_id).where(Patient.user_id == patient_id))
    return result.scalar_one_or_none()


async def _consent_hospital_id(
    db: AsyncSession, patient_id: uuid.UUID, patient_profile_id: uuid.UUID | None = None
) -> uuid.UUID | None:
    if patient_profile_id is not None:
        result = await db.execute(select(Patient.hospital_id).where(Patient.id == patient_profile_id))
        profile_hospital = result.scalar_one_or_none()
        if profile_hospital is not None:
            return profile_hospital
    return await _patient_hospital_id(db, patient_id)


def _refuse_staff_consent_write(current_user: User) -> None:
    """Only the patient may create or revoke a consent record for themselves.

    Refused here rather than by the role check so the caller learns why: a
    clinician who needs a consent recorded must use the patient's own session.
    The refusal is not audited in this change because the request transaction is
    rolled back when the 403 is raised.
    """
    if current_user.role == UserRole.PATIENT:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={"error": "consent_requires_patient", "reason": "patient_only"},
    )


def _enforce_consent_hospital(hospital_id: uuid.UUID | None, patient_hospital_id: uuid.UUID | None) -> None:
    """A staff actor may only touch consents of patients in their own hospital.
    Returns 404 rather than 403 so the endpoint does not confirm the record exists."""
    if hospital_id is not None and patient_hospital_id is not None and patient_hospital_id != hospital_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Consent not found")


async def _enforce_consent_patient_scope(db: AsyncSession, consent, patient_scope: uuid.UUID | None, detail: str) -> None:
    """Patients may access a consent filed for their login or for a profile owned by them."""
    if not patient_scope or consent.patient_id == patient_scope:
        return
    if consent.patient_profile_id is not None:
        result = await db.execute(select(Patient.user_id).where(Patient.id == consent.patient_profile_id))
        if result.scalar_one_or_none() == patient_scope:
            return
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


@router.post("", response_model=ConsentResponse, status_code=status.HTTP_201_CREATED)
async def create_consent(
    data: ConsentCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ADMIN, UserRole.PROVIDER, UserRole.PATIENT)),
    patient_scope: uuid.UUID | None = Depends(get_patient_scope),
    hospital_id: uuid.UUID | None = Depends(get_consent_hospital_scope),
):
    _refuse_staff_consent_write(current_user)
    profile = None
    if data.patient_profile_id is not None:
        result = await db.execute(select(Patient).where(Patient.id == data.patient_profile_id))
        profile = result.scalar_one_or_none()
        if profile is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Patient profile not found")
        if patient_scope and profile.user_id != patient_scope:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot create consent for another patient")
    if patient_scope and data.patient_id != patient_scope:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot create consent for another patient")
    patient_hospital_id = await _patient_hospital_id(db, data.patient_id)
    _enforce_consent_hospital(hospital_id, patient_hospital_id)
    if profile is not None:
        _enforce_consent_hospital(hospital_id, profile.hospital_id)
    service = ConsentService(db)
    consent = await service.create_consent(
        patient_id=data.patient_id,
        patient_profile_id=data.patient_profile_id,
        purpose=data.purpose,
        jurisdiction=data.jurisdiction,
        expires_at=data.expires_at,
        consent_data=data.consent_data,
        granted_by=current_user.id,
        hospital_id=patient_hospital_id,
        actor_role=current_user.role.value,
    )
    return consent


@router.get("/{consent_id}", response_model=ConsentResponse)
async def get_consent(
    consent_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ADMIN, UserRole.PROVIDER, UserRole.PATIENT)),
    patient_scope: uuid.UUID | None = Depends(get_patient_scope),
    hospital_id: uuid.UUID | None = Depends(get_consent_hospital_scope),
):
    service = ConsentService(db)
    consent = await service.get_consent(consent_id)
    if not consent:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Consent not found")
    await _enforce_consent_patient_scope(db, consent, patient_scope, "Access denied to this consent")
    _enforce_consent_hospital(hospital_id, await _consent_hospital_id(db, consent.patient_id, consent.patient_profile_id))
    return consent


@router.get("/patient/{patient_id}", response_model=list[ConsentResponse])
async def get_patient_consents(
    patient_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ADMIN, UserRole.PROVIDER, UserRole.PATIENT)),
    patient_scope: uuid.UUID | None = Depends(get_patient_scope),
    hospital_id: uuid.UUID | None = Depends(get_consent_hospital_scope),
):
    if patient_scope and patient_id != patient_scope:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot view another patient's consents")
    _enforce_consent_hospital(hospital_id, await _patient_hospital_id(db, patient_id))
    service = ConsentService(db)
    return await service.get_patient_consents(patient_id)


@router.post("/{consent_id}/revoke", response_model=ConsentResponse)
async def revoke_consent(
    consent_id: uuid.UUID,
    data: ConsentRevoke | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ADMIN, UserRole.PROVIDER, UserRole.PATIENT)),
    patient_scope: uuid.UUID | None = Depends(get_patient_scope),
    hospital_id: uuid.UUID | None = Depends(get_consent_hospital_scope),
):
    _refuse_staff_consent_write(current_user)
    service = ConsentService(db)
    consent = await service.get_consent(consent_id)
    if not consent:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Consent not found")
    await _enforce_consent_patient_scope(db, consent, patient_scope, "Cannot revoke another patient's consent")
    consent_hospital_id = await _consent_hospital_id(db, consent.patient_id, consent.patient_profile_id)
    _enforce_consent_hospital(hospital_id, consent_hospital_id)
    consent = await service.revoke_consent(
        consent_id,
        actor_id=current_user.id,
        hospital_id=consent_hospital_id,
        actor_role=current_user.role.value,
    )
    if not consent:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Consent not found or already revoked")
    return consent


@router.get("/{consent_id}/versions", response_model=list[ConsentVersionResponse])
async def get_consent_versions(
    consent_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ADMIN, UserRole.AUDITOR)),
    hospital_id: uuid.UUID | None = Depends(get_consent_hospital_scope),
):
    service = ConsentService(db)
    consent = await service.get_consent(consent_id)
    if not consent:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Consent not found")
    _enforce_consent_hospital(hospital_id, await _consent_hospital_id(db, consent.patient_id, consent.patient_profile_id))
    return await service.get_consent_versions(consent_id)
