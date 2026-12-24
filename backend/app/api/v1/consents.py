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


def _enforce_consent_hospital(hospital_id: uuid.UUID | None, patient_hospital_id: uuid.UUID | None) -> None:
    """A staff actor may only touch consents of patients in their own hospital.
    Returns 404 rather than 403 so the endpoint does not confirm the record exists."""
    if hospital_id is not None and patient_hospital_id is not None and patient_hospital_id != hospital_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Consent not found")


@router.post("", response_model=ConsentResponse, status_code=status.HTTP_201_CREATED)
async def create_consent(
    data: ConsentCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ADMIN, UserRole.PROVIDER, UserRole.PATIENT)),
    patient_scope: uuid.UUID | None = Depends(get_patient_scope),
    hospital_id: uuid.UUID | None = Depends(get_consent_hospital_scope),
):
    if patient_scope and data.patient_id != patient_scope:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot create consent for another patient")
    _enforce_consent_hospital(hospital_id, await _patient_hospital_id(db, data.patient_id))
    service = ConsentService(db)
    consent = await service.create_consent(
        patient_id=data.patient_id,
        purpose=data.purpose,
        jurisdiction=data.jurisdiction,
        expires_at=data.expires_at,
        consent_data=data.consent_data,
        granted_by=current_user.id,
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
    if patient_scope and consent.patient_id != patient_scope:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to this consent")
    _enforce_consent_hospital(hospital_id, await _patient_hospital_id(db, consent.patient_id))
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
    service = ConsentService(db)
    consent = await service.get_consent(consent_id)
    if not consent:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Consent not found")
    if patient_scope and consent.patient_id != patient_scope:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot revoke another patient's consent")
    _enforce_consent_hospital(hospital_id, await _patient_hospital_id(db, consent.patient_id))
    consent = await service.revoke_consent(consent_id, actor_id=current_user.id)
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
    _enforce_consent_hospital(hospital_id, await _patient_hospital_id(db, consent.patient_id))
    return await service.get_consent_versions(consent_id)
