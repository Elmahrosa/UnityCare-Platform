import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models.consent import ConsentPurpose, ConsentStatus


class ConsentCreate(BaseModel):
    patient_id: uuid.UUID
    patient_profile_id: uuid.UUID | None = None
    purpose: ConsentPurpose
    jurisdiction: str = "US"
    expires_at: datetime | None = None
    consent_data: dict | None = None


class ConsentResponse(BaseModel):
    id: uuid.UUID
    patient_id: uuid.UUID
    patient_profile_id: uuid.UUID | None = None
    purpose: ConsentPurpose
    status: ConsentStatus
    jurisdiction: str
    version: int
    expires_at: datetime | None
    consent_data: dict | None
    signature_hash: str | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class ConsentRevoke(BaseModel):
    reason: str | None = None


class ConsentVersionResponse(BaseModel):
    id: uuid.UUID
    consent_id: uuid.UUID
    version: int
    status: ConsentStatus
    snapshot: dict
    changed_by: uuid.UUID | None
    changed_at: datetime

    model_config = {"from_attributes": True}

