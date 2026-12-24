from datetime import datetime, timedelta

from sqlalchemy import desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from app.models.medical import (
    Appointment,
    AppointmentStatus,
    IcdCode,
    MedicalRecord,
    MedicalRecordVersion,
    VitalSigns,
)
from app.models.user import User
from app.utils.encryption import decrypt_phi, encrypt_phi


class AppointmentConflictError(ValueError):
    pass


class MedicalService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create_vitals(self, user_id, hospital_id=None, **kwargs):
        record = VitalSigns(user_id=user_id, hospital_id=hospital_id, **kwargs)
        self.db.add(record)
        await self.db.flush()
        return record

    async def get_latest_vitals(self, user_id, hospital_id=None):
        stmt = select(VitalSigns).where(VitalSigns.user_id == user_id)
        if hospital_id is not None:
            stmt = stmt.where(VitalSigns.hospital_id == hospital_id)
        result = await self.db.execute(stmt.order_by(desc(VitalSigns.recorded_at)).limit(1))
        return result.scalar_one_or_none()

    async def get_vitals_history(self, user_id, limit=20, hospital_id=None):
        stmt = select(VitalSigns).where(VitalSigns.user_id == user_id)
        if hospital_id is not None:
            stmt = stmt.where(VitalSigns.hospital_id == hospital_id)
        result = await self.db.execute(stmt.order_by(desc(VitalSigns.recorded_at)).limit(limit))
        return list(result.scalars().all())

    async def create_appointment(self, hospital_id=None, **kwargs):
        start = kwargs.pop("scheduled_at")
        if start.tzinfo is None:
            raise ValueError("scheduled_at must include a timezone")
        duration = kwargs.pop("duration_minutes", 30)
        if not 5 <= duration <= 240:
            raise ValueError("duration_minutes must be between 5 and 240")
        # Serialize bookings for this clinician in PostgreSQL so concurrent requests
        # cannot both pass the overlap check.
        doctor = await self.db.execute(select(User.id).where(User.id == kwargs["doctor_id"]).with_for_update())
        if doctor.scalar_one_or_none() is None:
            raise ValueError("Doctor does not exist")
        if hospital_id is not None:
            kwargs["hospital_id"] = hospital_id
        elif kwargs.get("hospital_id") is None:
            raise ValueError("Hospital assignment is required")
        start_utc = start.astimezone(datetime.now().astimezone().tzinfo).astimezone(__import__("datetime").timezone.utc)
        end = start_utc + timedelta(minutes=duration)
        stmt = select(Appointment).where(Appointment.doctor_id == kwargs["doctor_id"], Appointment.status.notin_([AppointmentStatus.CANCELLED, AppointmentStatus.NO_SHOW]), Appointment.scheduled_at < end)
        result = await self.db.execute(stmt)
        for existing in result.scalars().all():
            existing_start = existing.scheduled_at
            if existing_start.tzinfo is None:
                existing_start = existing_start.replace(tzinfo=__import__("datetime").timezone.utc)
            if existing_start + timedelta(minutes=existing.duration_minutes) > start_utc:
                raise AppointmentConflictError("Doctor already has an appointment in this time range")
        appointment = Appointment(**kwargs, scheduled_at=start_utc, duration_minutes=duration)
        self.db.add(appointment)
        await self.db.flush()
        return appointment

    async def get_appointment(self, appointment_id, hospital_id=None):
        stmt = select(Appointment).where(Appointment.id == appointment_id)
        if hospital_id is not None:
            stmt = stmt.where(Appointment.hospital_id == hospital_id)
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def update_appointment(self, appointment_id, hospital_id=None, **kwargs):
        appointment = await self.get_appointment(appointment_id, hospital_id)
        if not appointment:
            return None
        if set(kwargs) - {"status", "notes"}:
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
        if kwargs.get("notes") is not None:
            kwargs["notes"] = encrypt_phi(kwargs["notes"])
        for key, value in kwargs.items():
            if value is not None:
                setattr(appointment, key, value)
        await self.db.flush()
        if appointment.notes:
            appointment.notes = decrypt_phi(appointment.notes)
        return appointment

    async def get_appointments_by_doctor(self, doctor_id, skip=0, limit=50, hospital_id=None):
        stmt = select(Appointment).where(Appointment.doctor_id == doctor_id)
        if hospital_id is not None:
            stmt = stmt.where(Appointment.hospital_id == hospital_id)
        result = await self.db.execute(stmt.order_by(desc(Appointment.scheduled_at)).offset(skip).limit(limit))
        return [self._decrypt_appointment(a) for a in result.scalars().all()]

    async def get_appointments_by_patient(self, patient_id, skip=0, limit=50, hospital_id=None):
        stmt = select(Appointment).where(Appointment.patient_id == patient_id)
        if hospital_id is not None:
            stmt = stmt.where(Appointment.hospital_id == hospital_id)
        result = await self.db.execute(stmt.order_by(desc(Appointment.scheduled_at)).offset(skip).limit(limit))
        return [self._decrypt_appointment(a) for a in result.scalars().all()]

    @staticmethod
    def _decrypt_appointment(appointment):
        if appointment.notes:
            appointment.notes = decrypt_phi(appointment.notes)
        return appointment

    async def delete_appointment(self, appointment_id, hospital_id=None):
        appointment = await self.get_appointment(appointment_id, hospital_id)
        if not appointment:
            return False
        await self.db.delete(appointment)
        await self.db.flush()
        return True

    @staticmethod
    def _record_snapshot(record):
        return {key: (str(val) if hasattr(val := getattr(record, key), "hex") else val) for key in ("patient_id", "doctor_id", "hospital_id", "record_type", "title", "description", "icd_code", "icd_description", "data")}

    @staticmethod
    def _decrypt_record(record):
        """Decrypt for the response without marking the row dirty.

        Assigning the decrypted values onto the ORM attributes would be flushed
        on commit and would store the record in clear text.
        """
        if record is None:
            return None
        import json
        data = record.data
        if data and isinstance(data, dict) and set(data) == {"_encrypted"}:
            data = json.loads(decrypt_phi(data["_encrypted"]))
        for field, value in (
            ("title", decrypt_phi(record.title)),
            ("description", decrypt_phi(record.description)),
            ("icd_description", decrypt_phi(record.icd_description)),
            ("data", data),
        ):
            set_committed_value(record, field, value)
        return record

    async def create_medical_record(self, hospital_id=None, changed_by=None, **kwargs):
        if hospital_id is not None:
            kwargs["hospital_id"] = hospital_id
        for field in ("title", "description", "icd_description"):
            if kwargs.get(field) is not None:
                kwargs[field] = encrypt_phi(kwargs[field])
        if kwargs.get("data") is not None:
            import json
            kwargs["data"] = {"_encrypted": encrypt_phi(json.dumps(kwargs["data"], sort_keys=True))}
        record = MedicalRecord(**kwargs)
        self.db.add(record)
        await self.db.flush()
        self.db.add(MedicalRecordVersion(record_id=record.id, version=1, snapshot=self._record_snapshot(record), changed_by=changed_by))
        await self.db.flush()
        return self._decrypt_record(record)

    async def get_medical_record(self, record_id, hospital_id=None):
        stmt = select(MedicalRecord).where(MedicalRecord.id == record_id)
        if hospital_id is not None:
            stmt = stmt.where(MedicalRecord.hospital_id == hospital_id)
        result = await self.db.execute(stmt)
        record = result.scalar_one_or_none()
        return self._decrypt_record(record) if record else None

    async def get_records_by_patient(self, patient_id, skip=0, limit=50, hospital_id=None):
        stmt = select(MedicalRecord).where(MedicalRecord.patient_id == patient_id)
        if hospital_id is not None:
            stmt = stmt.where(MedicalRecord.hospital_id == hospital_id)
        result = await self.db.execute(stmt.order_by(desc(MedicalRecord.created_at)).offset(skip).limit(limit))
        return [self._decrypt_record(record) for record in result.scalars().all()]

    async def delete_medical_record(self, record_id, hospital_id=None):
        record = await self.get_medical_record(record_id, hospital_id)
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
