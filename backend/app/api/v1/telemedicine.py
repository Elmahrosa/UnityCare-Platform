import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt
from jwt.exceptions import PyJWTError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.middleware.access_control import HospitalScope
from app.middleware.auth import get_current_user, require_role
from app.models.medical import (
    Appointment,
    MedicalRecord,
    TelemedicineSession,
    TelemedicineSignal,
)
from app.models.user import User, UserRole
from app.schemas.telemedicine import SignalMessage
from app.services.audit import AuditService

router = APIRouter(prefix="/telemedicine", tags=["Telemedicine"])
bearer = HTTPBearer()


def _is_super_admin(user: User) -> bool:
    return user.role == UserRole.SUPER_ADMIN


async def _room_access(room_id: str, user: User, db: AsyncSession, hospital_id):
    result = await db.execute(select(TelemedicineSession, Appointment).join(Appointment, TelemedicineSession.appointment_id == Appointment.id).where(TelemedicineSession.room_id == room_id))
    row = result.one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Room not found")
    room, appointment = row
    participant = user.id in {appointment.doctor_id, appointment.patient_id}
    hospital_admin = user.role in {UserRole.ADMIN, UserRole.HOSPITAL_ADMIN} and hospital_id is not None and room.hospital_id == hospital_id
    if not (_is_super_admin(user) or participant or hospital_admin):
        raise HTTPException(status_code=404, detail="Room not found")
    if hospital_id is not None and room.hospital_id != hospital_id and not participant:
        raise HTTPException(status_code=404, detail="Room not found")
    return room, appointment


@router.post("/appointments/{appointment_id}/room")
async def create_room(appointment_id: uuid.UUID, current_user: User = Depends(require_role(UserRole.ADMIN, UserRole.HOSPITAL_ADMIN, UserRole.PROVIDER, UserRole.DOCTOR)), hospital_id: HospitalScope = None, db: AsyncSession = Depends(get_db)):
    stmt = select(Appointment).where(Appointment.id == appointment_id)
    if hospital_id is not None:
        stmt = stmt.where(Appointment.hospital_id == hospital_id)
    appointment = (await db.execute(stmt)).scalar_one_or_none()
    if not appointment:
        raise HTTPException(status_code=404, detail="Appointment not found")
    if not (_is_super_admin(current_user) or current_user.id == appointment.doctor_id or (current_user.role in {UserRole.ADMIN, UserRole.HOSPITAL_ADMIN} and current_user.hospital_id == appointment.hospital_id)):
        raise HTTPException(status_code=403, detail="Only the assigned clinician or same-hospital administrator may create the room")
    if appointment.hospital_id is None:
        raise HTTPException(status_code=409, detail="Appointment has no hospital assignment")
    room_id = str(appointment.id)
    result = await db.execute(select(TelemedicineSession).where(TelemedicineSession.appointment_id == appointment.id))
    room = result.scalar_one_or_none()
    if room is None:
        room = TelemedicineSession(hospital_id=appointment.hospital_id, appointment_id=appointment.id, room_id=room_id)
        db.add(room)
        await db.flush()
    expires = datetime.now(UTC) + timedelta(minutes=30)
    def issue(user_id, role):
        return jwt.encode({"sub": str(user_id), "role": role, "room": room_id, "type": "telemedicine", "exp": expires}, settings.jwt_secret, algorithm=settings.jwt_algorithm)
    await AuditService(db).log_event("telemedicine.room_created", "telemedicine_session", actor_id=current_user.id, resource_id=room_id)
    ice_servers = [{"urls": settings.stun_url}]
    if settings.turn_url and settings.turn_username and settings.turn_credential:
        ice_servers.append({"urls": settings.turn_url, "username": settings.turn_username, "credential": settings.turn_credential})
    return {"room_id": room_id, "expires_at": expires.isoformat(), "doctor_token": issue(appointment.doctor_id, "doctor"), "patient_token": issue(appointment.patient_id, "patient"), "ice_servers": ice_servers}


@router.post("/rooms/{room_id}/authorize")
async def authorize_room(room_id: str, credentials: HTTPAuthorizationCredentials = Depends(bearer), current_user: User = Depends(get_current_user), hospital_id: HospitalScope = None, db: AsyncSession = Depends(get_db)):
    try:
        payload = jwt.decode(credentials.credentials, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except PyJWTError as exc:
        raise HTTPException(status_code=401, detail="Invalid room token") from exc
    if payload.get("type") != "telemedicine" or payload.get("room") != room_id or payload.get("sub") != str(current_user.id):
        raise HTTPException(status_code=403, detail="Room token is not valid for this user and room")
    room, appointment = await _room_access(room_id, current_user, db, hospital_id)
    if payload.get("role") == "doctor" and appointment.doctor_id != current_user.id or payload.get("role") == "patient" and appointment.patient_id != current_user.id:
        raise HTTPException(status_code=403, detail="Room participant mismatch")
    if room.ended_at is not None:
        raise HTTPException(status_code=410, detail="Room has ended")
    return {"authorized": True, "room_id": room_id, "role": payload.get("role")}


@router.post("/rooms/{room_id}/signal")
async def post_signal(room_id: str, message: SignalMessage, current_user: User = Depends(get_current_user), hospital_id: HospitalScope = None, db: AsyncSession = Depends(get_db)):
    try:
        payload = SignalMessage.validate_size(message.payload)
    except ValueError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    room, _ = await _room_access(room_id, current_user, db, hospital_id)
    if room.ended_at is not None:
        raise HTTPException(status_code=410, detail="Room has ended")
    signal = TelemedicineSignal(room_id=room_id, sender_id=current_user.id, kind=message.kind, payload=payload)
    db.add(signal)
    await db.flush()
    return {"id": signal.id, "created_at": signal.created_at}


@router.get("/rooms/{room_id}/signal")
async def get_signals(room_id: str, after_id: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=200), current_user: User = Depends(get_current_user), hospital_id: HospitalScope = None, db: AsyncSession = Depends(get_db)):
    await _room_access(room_id, current_user, db, hospital_id)
    result = await db.execute(select(TelemedicineSignal).where(TelemedicineSignal.room_id == room_id, TelemedicineSignal.id > after_id, TelemedicineSignal.sender_id != current_user.id).order_by(TelemedicineSignal.id).limit(limit))
    return [{"id": s.id, "kind": s.kind, "payload": s.payload, "created_at": s.created_at} for s in result.scalars().all()]


@router.post("/rooms/{room_id}/notes/{record_id}")
async def attach_note(room_id: str, record_id: uuid.UUID, current_user: User = Depends(get_current_user), hospital_id: HospitalScope = None, db: AsyncSession = Depends(get_db)):
    room, appointment = await _room_access(room_id, current_user, db, hospital_id)
    if current_user.role not in {UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.HOSPITAL_ADMIN, UserRole.PROVIDER, UserRole.DOCTOR} or (current_user.id != appointment.doctor_id and not (current_user.role in {UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.HOSPITAL_ADMIN} and (current_user.role == UserRole.SUPER_ADMIN or current_user.hospital_id == room.hospital_id))):
        raise HTTPException(status_code=403, detail="Assigned clinician or same-hospital administrator required")
    record = (await db.execute(select(MedicalRecord).where(MedicalRecord.id == record_id, MedicalRecord.hospital_id == room.hospital_id, MedicalRecord.patient_id == appointment.patient_id))).scalar_one_or_none()
    if not record:
        raise HTTPException(status_code=404, detail="Clinical note not found for this patient and hospital")
    room.clinical_note_id = record_id
    room.ended_at = datetime.now(UTC)
    await AuditService(db).log_event("telemedicine.note_attached", "medical_record", actor_id=current_user.id, resource_id=str(record_id))
    return {"room_id": room_id, "clinical_note_id": str(record_id)}
