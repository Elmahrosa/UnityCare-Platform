from typing import Annotated
from uuid import UUID
from fastapi import Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.database import get_db
from app.middleware.auth import get_current_user
from app.models.user import User, UserRole
from app.models.patient import Patient


async def get_patient_scope(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> UUID | None:
    if current_user.role != UserRole.PATIENT:
        return None
    result = await db.execute(select(Patient.user_id).where(Patient.user_id == current_user.id, Patient.is_active.is_(True)))
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=403, detail="Patient profile not found")
    return current_user.id


async def get_hospital_scope(current_user: User = Depends(get_current_user)) -> UUID | None:
    """Only an explicit super-admin bypasses tenant filtering; legacy admins are tenant-scoped."""
    if current_user.role == UserRole.SUPER_ADMIN:
        return None
    if current_user.hospital_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Hospital assignment required")
    return current_user.hospital_id


def enforce_hospital(resource_hospital_id: UUID | None, hospital_id: UUID | None) -> None:
    """Hide unassigned and cross-tenant resources from non-super-admin users."""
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
