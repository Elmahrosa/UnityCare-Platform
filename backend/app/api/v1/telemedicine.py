from datetime import datetime, timedelta, timezone
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import jwt, JWTError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import settings
from app.database import get_db
from app.middleware.auth import get_current_user, require_role
from app.models.medical import Appointment, TelemedicineSession
from app.models.user import User, UserRole
from app.services.audit import AuditService

router = APIRouter(prefix="/telemedicine", tags=["Telemedicine"])
bearer = HTTPBearer()


@router.post("/appointments/{appointment_id}/room")
async def create_room(appointment_id: UUID, current_user: User = Depends(require_role(UserRole.ADMIN, UserRole.PROVIDER, UserRole.DOCTOR)), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Appointment).where(Appointment.id == appointment_id))
    appointment = result.scalar_one_or_none()
    if not appointment:
        raise HTTPException(status_code=404, detail="Appointment not found")
    if current_user.role not in {UserRole.ADMIN, UserRole.SUPER_ADMIN} and current_user.id != appointment.doctor_id:
        raise HTTPException(status_code=403, detail="Only the assigned clinician can create the room")
    hospital_id = appointment.hospital_id or current_user.hospital_id
    if hospital_id is None:
        raise HTTPException(status_code=400, detail="Appointment must belong to a hospital")
    room_id = str(appointment.id)
    result = await db.execute(select(TelemedicineSession).where(TelemedicineSession.appointment_id == appointment.id))
    room = result.scalar_one_or_none()
    if room is None:
        room = TelemedicineSession(hospital_id=hospital_id, appointment_id=appointment.id, room_id=room_id)
        db.add(room)
    expires = datetime.now(timezone.utc) + timedelta(minutes=30)
    def issue(user_id: UUID, role: str) -> str:
        return jwt.encode({"sub": str(user_id), "role": role, "room": room_id, "type": "telemedicine", "exp": expires}, settings.jwt_secret, algorithm=settings.jwt_algorithm)
    audit = AuditService(db)
    await audit.log_event("telemedicine.room_created", "telemedicine_session", actor_id=current_user.id, resource_id=room_id)
    return {"room_id": room_id, "expires_at": expires.isoformat(), "doctor_token": issue(appointment.doctor_id, "doctor"), "patient_token": issue(appointment.patient_id, "patient")}


@router.post("/rooms/{room_id}/authorize")
async def authorize_room(room_id: str, credentials: HTTPAuthorizationCredentials = Depends(bearer), current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    try:
        payload = jwt.decode(credentials.credentials, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except JWTError as exc:
        raise HTTPException(status_code=401, detail="Invalid room token") from exc
    if payload.get("type") != "telemedicine" or payload.get("room") != room_id or payload.get("sub") != str(current_user.id):
        raise HTTPException(status_code=403, detail="Room token is not valid for this user and room")
    result = await db.execute(select(TelemedicineSession).where(TelemedicineSession.room_id == room_id))
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Room not found")
    return {"authorized": True, "room_id": room_id, "role": payload.get("role")}


@router.post("/rooms/{room_id}/notes/{record_id}")
async def attach_note(room_id: str, record_id: UUID, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(TelemedicineSession).where(TelemedicineSession.room_id == room_id))
    room = result.scalar_one_or_none()
    if not room:
        raise HTTPException(status_code=404, detail="Room not found")
    if current_user.role not in {UserRole.ADMIN, UserRole.SUPER_ADMIN, UserRole.PROVIDER, UserRole.DOCTOR}:
        raise HTTPException(status_code=403, detail="Clinician role required")
    room.clinical_note_id = record_id
    room.ended_at = datetime.now(timezone.utc)
    await AuditService(db).log_event("telemedicine.note_attached", "medical_record", actor_id=current_user.id, resource_id=str(record_id))
    return {"room_id": room_id, "clinical_note_id": str(record_id)}
