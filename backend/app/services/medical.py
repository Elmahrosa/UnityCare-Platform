from datetime import datetime, timezone
from sqlalchemy import select, desc, or_
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.medical import VitalSigns, Appointment, AppointmentStatus, MedicalRecord, MedicalRecordVersion, IcdCode
from app.utils.encryption import encrypt_phi


class AppointmentConflictError(ValueError):
    pass


class MedicalService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create_vitals(self, user_id, **kwargs):
        record = VitalSigns(user_id=user_id, **kwargs)
        self.db.add(record)
        await self.db.flush()
        return record

    async def get_latest_vitals(self, user_id):
        result = await self.db.execute(select(VitalSigns).where(VitalSigns.user_id == user_id).order_by(desc(VitalSigns.recorded_at)).limit(1))
        return result.scalar_one_or_none()

    async def get_vitals_history(self, user_id, limit=20):
        result = await self.db.execute(select(VitalSigns).where(VitalSigns.user_id == user_id).order_by(desc(VitalSigns.recorded_at)).limit(limit))
        return list(result.scalars().all())

    async def create_appointment(self, **kwargs):
        start = kwargs["scheduled_at"]
        if start.tzinfo is None:
            raise ValueError("scheduled_at must include a timezone")
        duration = kwargs.pop("duration_minutes", 30)
        if not 5 <= duration <= 240:
            raise ValueError("duration_minutes must be between 5 and 240")
        end = start + __import__("datetime").timedelta(minutes=duration)
        stmt = select(Appointment).where(
            Appointment.doctor_id == kwargs["doctor_id"],
            Appointment.status.notin_([AppointmentStatus.CANCELLED, AppointmentStatus.NO_SHOW]),
            Appointment.scheduled_at < end,
        )
        result = await self.db.execute(stmt)
        for existing in result.scalars().all():
            existing_end = existing.scheduled_at + __import__("datetime").timedelta(minutes=existing.duration_minutes)
            if existing_end > start:
                raise AppointmentConflictError("Doctor already has an appointment in this time range")
        appointment = Appointment(**kwargs, duration_minutes=duration)
        self.db.add(appointment)
        await self.db.flush()
        return appointment

    async def get_appointment(self, appointment_id):
        result = await self.db.execute(select(Appointment).where(Appointment.id == appointment_id))
        return result.scalar_one_or_none()

    async def update_appointment(self, appointment_id, **kwargs):
        appointment = await self.get_appointment(appointment_id)
        if not appointment:
            return None
        allowed = {"status", "notes"}
        if set(kwargs) - allowed:
            raise ValueError("Only status and notes may be updated")
        if "status" in kwargs:
            transitions = {
                AppointmentStatus.SCHEDULED: {AppointmentStatus.CHECKED_IN, AppointmentStatus.CANCELLED, AppointmentStatus.NO_SHOW},
                AppointmentStatus.CHECKED_IN: {AppointmentStatus.IN_CONSULTATION, AppointmentStatus.CANCELLED, AppointmentStatus.NO_SHOW},
                AppointmentStatus.IN_CONSULTATION: {AppointmentStatus.COMPLETED},
            }
            next_status = kwargs["status"]
            if next_status != appointment.status and next_status not in transitions.get(appointment.status, set()):
                raise ValueError("Invalid appointment status transition")
        for key, value in kwargs.items():
            if value is not None:
                setattr(appointment, key, value)
        await self.db.flush()
        return appointment

    async def get_appointments_by_doctor(self, doctor_id, skip=0, limit=50):
        result = await self.db.execute(select(Appointment).where(Appointment.doctor_id == doctor_id).order_by(desc(Appointment.scheduled_at)).offset(skip).limit(limit))
        return list(result.scalars().all())

    async def get_appointments_by_patient(self, patient_id, skip=0, limit=50):
        result = await self.db.execute(select(Appointment).where(Appointment.patient_id == patient_id).order_by(desc(Appointment.scheduled_at)).offset(skip).limit(limit))
        return list(result.scalars().all())

    async def delete_appointment(self, appointment_id):
        appointment = await self.get_appointment(appointment_id)
        if not appointment:
            return False
        await self.db.delete(appointment)
        await self.db.flush()
        return True

    async def create_medical_record(self, **kwargs):
        for field in ("title", "description"):
            if kwargs.get(field) is not None:
                kwargs[field] = encrypt_phi(kwargs[field])
        if kwargs.get("data") is not None:
            import json
            kwargs["data"] = {"_encrypted": encrypt_phi(json.dumps(kwargs["data"], sort_keys=True))}
        record = MedicalRecord(**kwargs)
        self.db.add(record)
        await self.db.flush()
        return record

    async def get_medical_record(self, record_id):
        result = await self.db.execute(select(MedicalRecord).where(MedicalRecord.id == record_id))
        return result.scalar_one_or_none()

    async def get_records_by_patient(self, patient_id, skip=0, limit=50):
        result = await self.db.execute(select(MedicalRecord).where(MedicalRecord.patient_id == patient_id).order_by(desc(MedicalRecord.created_at)).offset(skip).limit(limit))
        return list(result.scalars().all())

    async def delete_medical_record(self, record_id):
        record = await self.get_medical_record(record_id)
        if not record:
            return False
        await self.db.delete(record)
        await self.db.flush()
        return True

    async def search_icd_codes(self, query, limit=20):
        result = await self.db.execute(select(IcdCode).where(IcdCode.is_active.is_(True), or_(IcdCode.code.ilike(f"%{query}%"), IcdCode.description.ilike(f"%{query}%"))).limit(limit))
        return list(result.scalars().all())

    async def get_icd_code(self, code):
        result = await self.db.execute(select(IcdCode).where(IcdCode.code == code, IcdCode.is_active.is_(True)))
        return result.scalar_one_or_none()

    async def create_icd_code(self, code, description, category=None):
        existing = await self.get_icd_code(code)
        if existing:
            return existing
        code_record = IcdCode(code=code, description=description, category=category)
        self.db.add(code_record)
        await self.db.flush()
        return code_record
