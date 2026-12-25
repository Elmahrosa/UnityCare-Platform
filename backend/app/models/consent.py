import enum
import uuid
from datetime import UTC, datetime

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.types import PORTABLE_JSON


class ConsentPurpose(str, enum.Enum):
    TREATMENT = "treatment"
    DATA_SHARING = "data_sharing"
    AI_PROCESSING = "ai_processing"
    RESEARCH = "research"
    CROSS_BORDER = "cross_border"


class ConsentStatus(str, enum.Enum):
    ACTIVE = "active"
    REVOKED = "revoked"
    EXPIRED = "expired"


class Consent(Base):
    __tablename__ = "consents"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    patient_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    patient_profile_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("patients.id", ondelete="SET NULL", name="fk_consents_patient_profile_id_patients"),
        nullable=True,
        index=True,
    )
    purpose: Mapped[ConsentPurpose] = mapped_column(SAEnum(ConsentPurpose, values_callable=lambda cls: [e.value for e in cls]), nullable=False)
    status: Mapped[ConsentStatus] = mapped_column(SAEnum(ConsentStatus, values_callable=lambda cls: [e.value for e in cls]), default=ConsentStatus.ACTIVE, nullable=False)
    jurisdiction: Mapped[str] = mapped_column(String(5), default="US")
    granted_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    consent_data: Mapped[dict | None] = mapped_column(PORTABLE_JSON, nullable=True)
    version: Mapped[int] = mapped_column(default=1)
    signature_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC), onupdate=lambda: datetime.now(UTC))

    patient = relationship("User", back_populates="consents", lazy="selectin", foreign_keys=[patient_id])
    patient_profile = relationship("Patient", lazy="selectin", foreign_keys=[patient_profile_id])


class ConsentVersion(Base):
    __tablename__ = "consent_versions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    consent_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("consents.id", ondelete="CASCADE"), nullable=False)
    version: Mapped[int] = mapped_column(nullable=False)
    status: Mapped[ConsentStatus] = mapped_column(SAEnum(ConsentStatus, values_callable=lambda cls: [e.value for e in cls]), nullable=False)
    snapshot: Mapped[dict] = mapped_column(PORTABLE_JSON, nullable=False)
    changed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
