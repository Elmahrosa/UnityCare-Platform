import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models.medical import AppointmentStatus


class VitalSignsCreate(BaseModel):
    heart_rate: int | None = None
    oxygen_saturation: float | None = None
    blood_pressure_systolic: int | None = None
    blood_pressure_diastolic: int | None = None
    temperature: float | None = None


class VitalSignsResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    heart_rate: int | None = None
    oxygen_saturation: float | None = None
    blood_pressure_systolic: int | None = None
    blood_pressure_diastolic: int | None = None
    temperature: float | None = None
    recorded_at: datetime
    created_at: datetime

    model_config = {"from_attributes": True}


class AppointmentCreate(BaseModel):
    patient_id: uuid.UUID
    doctor_id: uuid.UUID
    reason: str | None = None
    notes: str | None = None
    scheduled_at: datetime


class AppointmentUpdate(BaseModel):
    status: AppointmentStatus | None = None
    notes: str | None = None


class AppointmentResponse(BaseModel):
    id: uuid.UUID
    patient_id: uuid.UUID
    doctor_id: uuid.UUID
    status: AppointmentStatus
    reason: str | None = None
    notes: str | None = None
    scheduled_at: datetime
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class MedicalRecordCreate(BaseModel):
    patient_id: uuid.UUID
    doctor_id: uuid.UUID | None = None
    record_type: str
    title: str
    description: str | None = None
    icd_code: str | None = None
    icd_description: str | None = None
    data: dict | None = None


class MedicalRecordResponse(BaseModel):
    id: uuid.UUID
    patient_id: uuid.UUID
    doctor_id: uuid.UUID | None = None
    record_type: str
    title: str
    description: str | None = None
    icd_code: str | None = None
    icd_description: str | None = None
    data: dict | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class IcdCodeCreate(BaseModel):
    code: str
    description: str
    category: str | None = None


class IcdCodeResponse(BaseModel):
    id: uuid.UUID
    code: str
    description: str
    category: str | None = None
    is_active: bool

    model_config = {"from_attributes": True}
