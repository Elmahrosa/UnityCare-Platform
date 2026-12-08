from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.middleware.auth import get_current_user
from app.models.patient import Patient
from app.models.user import User, UserRole
from app.services.audit import log_audit_entry


async def _record_denial(db, user, action, resource, reason, hospital_id=None):
    try:
        await log_audit_entry(db, hospital_id=hospital_id, actor_id=user.id, actor_role=user.role.value,
            action="access.denied", resource_type=resource, input_data={"attempted_action": action},
            rule_path=["authentication", "hospital_scope"], human_readable_rationale=reason)
        await db.commit()
    except Exception:
        await db.rollback()


async def get_patient_scope(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> UUID | None:
    if current_user.role != UserRole.PATIENT:
        return None
    result = await db.execute(select(Patient.user_id).where(Patient.user_id == current_user.id, Patient.is_active.is_(True)))
    if not result.scalar_one_or_none():
        await _record_denial(db, current_user, "patient_scope", "patient", "Patient profile is missing or inactive.", current_user.hospital_id)
        raise HTTPException(status_code=403, detail="Patient profile not found")
    return current_user.id


async def get_hospital_scope(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> UUID | None:
    if current_user.role == UserRole.SUPER_ADMIN:
        return None
    if current_user.hospital_id is None:
        await _record_denial(db, current_user, "hospital_scope", "hospital", "The actor has no assigned hospital.")
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Hospital assignment required")
    return current_user.hospital_id


def enforce_hospital(resource_hospital_id: UUID | None, hospital_id: UUID | None) -> None:
    if hospital_id is not None and resource_hospital_id != hospital_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resource not found")


def require_staff_role(*roles: UserRole):
    allowed = set(roles)
    async def guard(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed:
            raise HTTPException(status_code=403, detail="Insufficient permissions")
        return current_user
    return guard

HospitalScope = Annotated[UUID | None, Depends(get_hospital_scope)]
