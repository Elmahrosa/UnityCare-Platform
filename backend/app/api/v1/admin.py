import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.middleware.access_control import enforce_hospital, get_hospital_scope
from app.middleware.auth import get_current_user, require_role
from app.models.user import User, UserRole
from app.schemas.user import UserResponse, UserUpdate
from app.services.auth import AuthService

router = APIRouter(prefix="/admin", tags=["Admin"])
HospitalScope = Annotated[uuid.UUID | None, Depends(get_hospital_scope)]


@router.get("/users/me", response_model=UserResponse)
async def get_me(current_user: User = Depends(get_current_user)):
    return current_user


@router.get("/users", response_model=list[UserResponse])
async def list_users(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ADMIN)),
    hospital_id: HospitalScope = None,
):
    auth = AuthService(db)
    return await auth.list_users(skip=skip, limit=limit, hospital_id=hospital_id)


@router.get("/users/{user_id}", response_model=UserResponse)
async def get_user(
    user_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ADMIN, UserRole.AUDITOR)),
    hospital_id: HospitalScope = None,
):
    auth = AuthService(db)
    user = await auth.get_user_by_id(user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    enforce_hospital(user.hospital_id, hospital_id)
    return user


@router.patch("/users/{user_id}", response_model=UserResponse)
async def update_user(
    user_id: uuid.UUID,
    data: UserUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ADMIN)),
    hospital_id: HospitalScope = None,
):
    auth = AuthService(db)
    user = await auth.get_user_by_id(user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    enforce_hospital(user.hospital_id, hospital_id)
    if data.full_name is not None:
        user.full_name = data.full_name
    if data.locale is not None:
        user.locale = data.locale
    await db.flush()
    return user
