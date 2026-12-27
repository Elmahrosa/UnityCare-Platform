#!/usr/bin/env python3
"""Seed synthetic demo data into a UnityCare database.

Purpose
-------
Give a prospect a database they can log into and click through: a demo hospital,
a handful of obviously fake patients with consent records, vitals, appointments,
medical records, an ICD catalogue and an audit trail, plus demo logins with fixed
passwords.

Everything this script writes is synthetic. Names are "Demo Patient Alpha" and
friends, every contact address is on example.com (RFC 2606, reserved for
documentation) and every phone number is in the +2000000000xx range.

Usage
-----
    # inside the compose network (working dir /app, PYTHONPATH=/app)
    docker compose exec backend python -m scripts.seed_demo

    # directly, from the backend directory
    python scripts/seed_demo.py

    # remove only what this script created
    docker compose exec backend python -m scripts.seed_demo --reset

    # enable MFA on the staff demo logins with a fixed TOTP secret
    docker compose exec backend python -m scripts.seed_demo --with-mfa

Idempotency and the marker
--------------------------
Every row is addressed by a deterministic id derived from SEED_NAMESPACE, and the
row also carries MARKER in a free-text or JSON column (hospital name, patient
FHIR meta tag, consent_data, audit event details, ICD category). A
second run finds the rows it created and leaves them alone, so it never
duplicates anything.

--reset deletes the rows carrying the marker and nothing else: the demo hospital,
its users, patients, consents, vitals, appointments, records, ICD catalogue rows
and the demo audit events. Rows that existed before the seed are never touched.

Three documented exceptions, all caused by the audit trail being deliberately
hard to rewrite:

* audit_logs (the compliance ledger) is never written by this script. Revision
  003 makes it append-only with a database trigger and ties it to the hospital
  with ON DELETE RESTRICT, so one demo row there would make the demo hospital
  impossible to remove. Demo data stays in audit_events, which is what the
  admin audit screen reads.
* audit_events is a single global SHA-256 chain, so a demo entry can only be
  removed while it is still at the tail (see _reset_legacy_audit_events()). If
  real activity was appended after it, the entry is left in place as inert demo
  data rather than rewriting the chain of rows this script did not create.
* A demo login that has been used appears as an actor in audit_logs, and the
  ledger's ON DELETE SET NULL cannot fire on an append-only table, so the
  account row cannot be deleted. Reset deactivates those accounts and replaces
  their password instead, and reports them.

Safety
------
The script refuses to run against ENVIRONMENT=production or staging unless
--force is passed, because fixed demo passwords do not belong on a live tenant.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

# Allow `python scripts/seed_demo.py` from the backend directory as well as
# `python -m scripts.seed_demo` from the container workdir.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import async_session
from app.models.audit import AuditEvent, AuditLog
from app.models.consent import Consent, ConsentPurpose, ConsentStatus, ConsentVersion
from app.models.medical import (
    Appointment,
    AppointmentStatus,
    Hospital,
    IcdCode,
    MedicalRecord,
    MedicalRecordVersion,
    TelemedicineSession,
    VitalSigns,
)
from app.models.patient import Patient
from app.models.user import Session, User, UserRole
from app.services.fhir import FHIRService
from app.services.medical import MedicalService
from app.utils.hashing import compute_consent_hash, compute_event_hash
from app.utils.security import hash_password, verify_password

# --------------------------------------------------------------------------
# Marker and deterministic ids
# --------------------------------------------------------------------------

SEED_NAMESPACE = uuid.UUID("2f1c8a54-93b7-4a6e-8d02-7c5e19b4f6a3")
MARKER = "unitycare-demo-seed/v1"
TAG_SYSTEM = "https://unitycare.example/demo-seed"

HOSPITAL_NAME = "UnityCare Demo Hospital (synthetic data)"
JURISDICTION = "EG"
ICD_CATEGORY = f"Synthetic demo catalogue ({MARKER})"

# Fixed demo TOTP secret, only used with --with-mfa. Documented on purpose: it
# is a demo account, not a personal one.
DEMO_TOTP_SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"


def sid(kind: str) -> uuid.UUID:
    """Deterministic id for one seeded row, stable across runs and databases."""
    return uuid.uuid5(SEED_NAMESPACE, kind)


HOSPITAL_ID = sid("hospital")


# --------------------------------------------------------------------------
# Demo data
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class DemoUser:
    key: str
    email: str
    full_name: str
    role: UserRole
    password: str

    @property
    def id(self) -> uuid.UUID:
        return sid(f"user:{self.key}")


ADMIN = DemoUser(
    key="admin",
    email="demo.admin@example.com",
    full_name="Demo Admin (synthetic)",
    role=UserRole.ADMIN,
    password="DemoAdmin!2026",
)

CLINICIAN = DemoUser(
    key="clinician",
    email="demo.doctor@example.com",
    full_name="Dr. Demo Clinician (synthetic)",
    role=UserRole.DOCTOR,
    password="DemoClinician!2026",
)

PATIENT_USERS = (
    DemoUser(
        key="patient-alpha",
        email="demo.patient1@example.com",
        full_name="Demo Patient Alpha (synthetic)",
        role=UserRole.PATIENT,
        password="DemoPatient!2026",
    ),
    DemoUser(
        key="patient-beta",
        email="demo.patient2@example.com",
        full_name="Demo Patient Beta (synthetic)",
        role=UserRole.PATIENT,
        password="DemoPatient!2026",
    ),
    DemoUser(
        key="patient-gamma",
        email="demo.patient3@example.com",
        full_name="Demo Patient Gamma (synthetic)",
        role=UserRole.PATIENT,
        password="DemoPatient!2026",
    ),
)

DEMO_USERS: tuple[DemoUser, ...] = (ADMIN, CLINICIAN, *PATIENT_USERS)
PATIENTS_BY_KEY = {user.key: user for user in PATIENT_USERS}


@dataclass(frozen=True)
class DemoPatient:
    key: str
    user_key: str
    fhir_id: str
    family: str
    given: str
    gender: str
    birth_date: str
    city: str
    phone: str


DEMO_PATIENTS: tuple[DemoPatient, ...] = (
    DemoPatient(
        key="alpha",
        user_key="patient-alpha",
        fhir_id="demo-patient-alpha",
        family="Patientalpha",
        given="Demo",
        gender="female",
        birth_date="1985-03-14",
        city="Demo City",
        phone="+200000000001",
    ),
    DemoPatient(
        key="beta",
        user_key="patient-beta",
        fhir_id="demo-patient-beta",
        family="Patientbeta",
        given="Demo",
        gender="male",
        birth_date="1972-11-02",
        city="Example Town",
        phone="+200000000002",
    ),
    DemoPatient(
        key="gamma",
        user_key="patient-gamma",
        fhir_id="demo-patient-gamma",
        family="Patientgamma",
        given="Demo",
        gender="female",
        birth_date="1994-07-21",
        city="Sample Village",
        phone="+200000000003",
    ),
)

# purpose -> status, per patient key. Enough spread to show active, revoked and
# expired rows on the consent screen.
DEMO_CONSENTS: dict[str, tuple[tuple[ConsentPurpose, ConsentStatus], ...]] = {
    "alpha": (
        (ConsentPurpose.TREATMENT, ConsentStatus.ACTIVE),
        (ConsentPurpose.DATA_SHARING, ConsentStatus.ACTIVE),
        (ConsentPurpose.RESEARCH, ConsentStatus.ACTIVE),
    ),
    "beta": (
        (ConsentPurpose.TREATMENT, ConsentStatus.ACTIVE),
        (ConsentPurpose.AI_PROCESSING, ConsentStatus.REVOKED),
        (ConsentPurpose.CROSS_BORDER, ConsentStatus.ACTIVE),
    ),
    "gamma": (
        (ConsentPurpose.TREATMENT, ConsentStatus.ACTIVE),
        (ConsentPurpose.DATA_SHARING, ConsentStatus.EXPIRED),
    ),
}

# (days_ago, heart_rate, spo2, systolic, diastolic, temperature)
DEMO_VITALS: dict[str, tuple[tuple[int, int, float, int, int, float], ...]] = {
    "alpha": (
        (6, 78, 97.0, 126, 82, 36.8),
        (4, 74, 98.0, 121, 79, 36.6),
        (2, 71, 98.0, 118, 76, 36.5),
        (0, 72, 98.0, 118, 76, 36.7),
    ),
    "beta": (
        (5, 84, 95.0, 138, 88, 37.1),
        (3, 80, 96.0, 134, 85, 36.9),
        (0, 76, 97.0, 130, 82, 36.8),
    ),
    "gamma": (
        (2, 68, 99.0, 112, 70, 36.4),
        (0, 66, 99.0, 110, 68, 36.5),
    ),
}

# (key, patient_key, day_offset, hour, minute, status, reason)
# day_offset 0 is today, so the clinician dashboard always has a queue.
DEMO_APPOINTMENTS: tuple[tuple[str, str, int, int, int, AppointmentStatus, str], ...] = (
    ("a1", "alpha", 0, 9, 0, AppointmentStatus.COMPLETED, "Annual cardiac review (demo)"),
    ("a2", "beta", 0, 10, 30, AppointmentStatus.CHECKED_IN, "Blood pressure follow-up (demo)"),
    ("a3", "gamma", 0, 11, 15, AppointmentStatus.SCHEDULED, "New patient consultation (demo)"),
    ("a4", "alpha", 0, 14, 0, AppointmentStatus.SCHEDULED, "Lab results review (demo)"),
    ("a5", "beta", -1, 15, 30, AppointmentStatus.COMPLETED, "Medication review (demo)"),
    ("a6", "gamma", 1, 9, 45, AppointmentStatus.SCHEDULED, "Vaccination appointment (demo)"),
)

# (key, patient_key, record_type, title, icd_code, icd_description, description)
DEMO_RECORDS: tuple[tuple[str, str, str, str, str, str, str], ...] = (
    (
        "r1",
        "alpha",
        "consultation",
        "Demo consultation note - hypertension review",
        "I10",
        "Essential (primary) hypertension",
        "Synthetic note: blood pressure stable on current treatment. No changes made.",
    ),
    (
        "r2",
        "beta",
        "lab_result",
        "Demo lab result - HbA1c",
        "E11.9",
        "Type 2 diabetes mellitus without complications",
        "Synthetic note: HbA1c 6.8 percent. Continue current plan and recheck in three months.",
    ),
    (
        "r3",
        "gamma",
        "consultation",
        "Demo consultation note - asthma review",
        "J45.0",
        "Predominantly allergic asthma",
        "Synthetic note: inhaler technique reviewed, symptoms well controlled.",
    ),
)

DEMO_ICD_CODES: tuple[tuple[str, str], ...] = (
    ("I10", "Essential (primary) hypertension"),
    ("E11.9", "Type 2 diabetes mellitus without complications"),
    ("J45.0", "Predominantly allergic asthma"),
    ("J44.9", "Chronic obstructive pulmonary disease, unspecified"),
    ("N18.3", "Chronic kidney disease, stage 3 (moderate)"),
    ("E78.5", "Hyperlipidemia, unspecified"),
    ("M17.0", "Bilateral primary osteoarthritis of knee"),
    ("Z23", "Encounter for immunization"),
)

# (key, action, resource_type, actor_key, rationale, details)
DEMO_AUDIT: tuple[tuple[str, str, str, str, str, dict], ...] = (
    ("e1", "user.login", "session", "admin", "Demo administrator signed in.", {"method": "password"}),
    ("e2", "patient.created", "patient", "admin", "Demo patient profile created from synthetic data.", {"source": "demo-seed"}),
    ("e3", "consent.created", "consent", "patient-alpha", "Synthetic consent recorded for treatment.", {"purpose": "treatment"}),
    ("e4", "vitals.recorded", "vitals", "clinician", "Demo vital signs recorded during consultation.", {"source": "demo-seed"}),
    ("e5", "appointment.created", "appointment", "clinician", "Demo appointment booked for the clinician queue.", {"source": "demo-seed"}),
    ("e6", "patient.viewed", "patient", "clinician", "Demo clinician opened a synthetic patient record.", {"purpose": "treatment"}),
    ("e7", "consent.revoked", "consent", "patient-beta", "Synthetic patient withdrew AI processing consent.", {"purpose": "ai_processing"}),
    ("e8", "user.login", "session", "clinician", "Demo clinician signed in.", {"method": "password"}),
)


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _describe_db() -> str:
    """Database target with any password removed."""
    url = settings.database_url
    if "@" in url and "//" in url:
        scheme, rest = url.split("//", 1)
        credentials, host = rest.split("@", 1)
        user = credentials.split(":", 1)[0]
        return f"{scheme}//{user}@{host}"
    return url


def _today_at(hour: int, minute: int, day_offset: int = 0) -> datetime:
    """UTC datetime on the current date (plus offset) at a fixed clock time."""
    now = datetime.now(UTC)
    day = (now + timedelta(days=day_offset)).date()
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=UTC)


def _user_key_for(patient_key: str) -> str:
    """Login account that owns a demo patient profile."""
    return next(p.user_key for p in DEMO_PATIENTS if p.key == patient_key)


def _patient_resource(patient: DemoPatient) -> dict:
    return {
        "resourceType": "Patient",
        "id": patient.fhir_id,
        "meta": {
            "tag": [{"system": TAG_SYSTEM, "code": MARKER, "display": "Synthetic demo data"}],
            "profile": ["http://hl7.org/fhir/StructureDefinition/Patient"],
        },
        "identifier": [{"system": "urn:unitycare:demo-id", "value": f"DEMO-{patient.key.upper()}"}],
        "active": True,
        "name": [{"use": "official", "family": patient.family, "given": [patient.given]}],
        "gender": patient.gender,
        "birthDate": patient.birth_date,
        "telecom": [
            {"system": "email", "value": PATIENTS_BY_KEY[patient.user_key].email, "use": "home"},
            {"system": "phone", "value": patient.phone, "use": "mobile"},
        ],
        "address": [{"use": "home", "line": ["1 Example Street"], "city": patient.city, "country": "EG"}],
        "contact": [
            {
                "relationship": [{"text": "Emergency contact (synthetic)"}],
                "name": {"family": "Examplecontact", "given": ["Demo"]},
                "telecom": [{"system": "phone", "value": "+200000000099"}],
            }
        ],
    }


class Counts:
    """Per-table tally of what the run created, refreshed and skipped."""

    def __init__(self) -> None:
        self.created: dict[str, int] = {}
        self.updated: dict[str, int] = {}
        self.skipped: dict[str, int] = {}

    def _bump(self, bucket: dict[str, int], table: str, amount: int = 1) -> None:
        if amount:
            bucket[table] = bucket.get(table, 0) + amount

    def created_(self, table: str, amount: int = 1) -> None:
        self._bump(self.created, table, amount)

    def updated_(self, table: str, amount: int = 1) -> None:
        self._bump(self.updated, table, amount)

    def skipped_(self, table: str, amount: int = 1) -> None:
        self._bump(self.skipped, table, amount)


# --------------------------------------------------------------------------
# Seeding
# --------------------------------------------------------------------------


async def ensure_hospital(db: AsyncSession, counts: Counts) -> Hospital:
    hospital = await db.get(Hospital, HOSPITAL_ID)
    if hospital is None:
        hospital = Hospital(id=HOSPITAL_ID, name=HOSPITAL_NAME, is_active=True)
        db.add(hospital)
        await db.flush()
        counts.created_("hospitals")
        return hospital

    if hospital.name != HOSPITAL_NAME:
        raise SystemExit(
            f"Refusing to continue: hospital {HOSPITAL_ID} exists but is named "
            f"{hospital.name!r}, not {HOSPITAL_NAME!r}. That row is not ours."
        )
    if not hospital.is_active:
        hospital.is_active = True
        counts.updated_("hospitals")
    counts.skipped_("hospitals")
    return hospital


async def ensure_users(db: AsyncSession, counts: Counts, with_mfa: bool) -> dict[str, User]:
    users: dict[str, User] = {}
    for demo in DEMO_USERS:
        user = await db.get(User, demo.id)
        if user is None:
            user = User(
                id=demo.id,
                email=demo.email,
                password_hash=hash_password(demo.password),
                full_name=demo.full_name,
                role=demo.role,
                hospital_id=HOSPITAL_ID,
                mfa_enabled=with_mfa,
                mfa_secret=DEMO_TOTP_SECRET if with_mfa else None,
                is_active=True,
                locale="en",
                failed_login_attempts=0,
                locked_until=None,
            )
            db.add(user)
            await db.flush()
            counts.created_("users")
        else:
            # Repair the handful of fields that make the account demo-able. This
            # only ever touches rows this script created (deterministic id).
            changed = False
            for attribute, value in (
                ("email", demo.email),
                ("full_name", demo.full_name),
                ("role", demo.role),
                ("hospital_id", HOSPITAL_ID),
                ("is_active", True),
                ("mfa_enabled", with_mfa),
                ("mfa_secret", DEMO_TOTP_SECRET if with_mfa else None),
                ("failed_login_attempts", 0),
                ("locked_until", None),
            ):
                if getattr(user, attribute) != value:
                    setattr(user, attribute, value)
                    changed = True
            if not verify_password(demo.password, user.password_hash):
                user.password_hash = hash_password(demo.password)
                changed = True
            if changed:
                counts.updated_("users")
            else:
                counts.skipped_("users")
        users[demo.key] = user
    return users


async def ensure_patients(
    db: AsyncSession, counts: Counts, users: dict[str, User]
) -> dict[str, Patient]:
    fhir = FHIRService(db)
    patients: dict[str, Patient] = {}
    for demo in DEMO_PATIENTS:
        existing = await db.execute(select(Patient).where(Patient.fhir_id == demo.fhir_id))
        patient = existing.scalar_one_or_none()
        if patient is None:
            patient = await fhir.create_patient(
                _patient_resource(demo),
                user_id=users[demo.user_key].id,
                hospital_id=HOSPITAL_ID,
            )
            counts.created_("patients")
        else:
            if patient.user_id is None:
                patient.user_id = users[demo.user_key].id
                counts.updated_("patients")
            else:
                counts.skipped_("patients")
        patients[demo.key] = patient
    return patients


async def ensure_consents(
    db: AsyncSession, counts: Counts, users: dict[str, User], patients: dict[str, Patient]
) -> None:
    for patient_key, purposes in DEMO_CONSENTS.items():
        patient_user = users[_user_key_for(patient_key)]
        profile = patients[patient_key]
        for purpose, status in purposes:
            consent_id = sid(f"consent:{patient_key}:{purpose.value}")
            existing = await db.get(Consent, consent_id)
            if existing is not None:
                counts.skipped_("consents")
                continue
            data = {
                "seed": MARKER,
                "purpose": purpose.value,
                "channel": "demo-seed",
                "statement": "Synthetic consent recorded for demonstration only.",
            }
            consent = Consent(
                id=consent_id,
                patient_id=patient_user.id,
                patient_profile_id=profile.id,
                purpose=purpose,
                status=status,
                jurisdiction=JURISDICTION,
                granted_by=patient_user.id,
                expires_at=None,
                consent_data=data,
                version=1,
                signature_hash=compute_consent_hash(data),
            )
            db.add(consent)
            await db.flush()
            db.add(
                ConsentVersion(
                    id=sid(f"consent-version:{patient_key}:{purpose.value}:1"),
                    consent_id=consent.id,
                    version=1,
                    status=status,
                    snapshot={
                        "purpose": purpose.value,
                        "jurisdiction": JURISDICTION,
                        "status": status.value,
                        "data": data,
                        "seed": MARKER,
                    },
                    changed_by=patient_user.id,
                )
            )
            await db.flush()
            counts.created_("consents")
            counts.created_("consent_versions")


async def ensure_vitals(db: AsyncSession, counts: Counts, users: dict[str, User]) -> None:
    service = MedicalService(db)
    now = datetime.now(UTC)
    for patient in DEMO_PATIENTS:
        user = users[patient.user_key]
        for index, (days_ago, hr, spo2, systolic, diastolic, temperature) in enumerate(
            DEMO_VITALS[patient.key]
        ):
            vitals_id = sid(f"vitals:{patient.key}:{index}")
            if await db.get(VitalSigns, vitals_id) is not None:
                counts.skipped_("vitals")
                continue
            await service.create_vitals(
                user_id=user.id,
                hospital_id=HOSPITAL_ID,
                id=vitals_id,
                heart_rate=hr,
                oxygen_saturation=spo2,
                blood_pressure_systolic=systolic,
                blood_pressure_diastolic=diastolic,
                temperature=temperature,
                recorded_at=now - timedelta(days=days_ago, hours=2),
            )
            counts.created_("vitals")


async def ensure_appointments(db: AsyncSession, counts: Counts, users: dict[str, User]) -> None:
    service = MedicalService(db)
    doctor = users[CLINICIAN.key]
    today = datetime.now(UTC).date()
    for key, patient_key, day_offset, hour, minute, status, reason in DEMO_APPOINTMENTS:
        appointment_id = sid(f"appointment:{key}")
        scheduled_at = _today_at(hour, minute, day_offset)
        existing = await db.get(Appointment, appointment_id)
        if existing is not None:
            # Keep today's queue pointing at today so the demo never shows an
            # empty clinician dashboard after a day or two.
            existing_date = existing.scheduled_at.date()
            if day_offset == 0 and existing_date != today:
                existing.scheduled_at = scheduled_at
                counts.updated_("appointments")
            else:
                counts.skipped_("appointments")
            continue
        user_key = _user_key_for(patient_key)
        await service.create_appointment(
            hospital_id=HOSPITAL_ID,
            id=appointment_id,
            patient_id=users[user_key].id,
            doctor_id=doctor.id,
            status=status,
            reason=reason,
            notes=None,
            scheduled_at=scheduled_at,
            duration_minutes=30,
        )
        counts.created_("appointments")


async def ensure_records(db: AsyncSession, counts: Counts, users: dict[str, User]) -> None:
    service = MedicalService(db)
    for key, patient_key, record_type, title, icd_code, icd_description, description in DEMO_RECORDS:
        record_id = sid(f"record:{key}")
        if await db.get(MedicalRecord, record_id) is not None:
            counts.skipped_("medical_records")
            continue
        user_key = _user_key_for(patient_key)
        await service.create_medical_record(
            hospital_id=HOSPITAL_ID,
            changed_by=users[CLINICIAN.key].id,
            id=record_id,
            patient_id=users[user_key].id,
            doctor_id=users[CLINICIAN.key].id,
            record_type=record_type,
            title=title,
            description=description,
            icd_code=icd_code,
            icd_description=icd_description,
            data={"seed": MARKER, "synthetic": True},
        )
        counts.created_("medical_records")


async def ensure_icd_codes(db: AsyncSession, counts: Counts) -> None:
    for code, description in DEMO_ICD_CODES:
        existing = await db.execute(select(IcdCode).where(IcdCode.code == code))
        if existing.scalar_one_or_none() is not None:
            counts.skipped_("icd_codes")
            continue
        db.add(
            IcdCode(
                id=sid(f"icd:{code}"),
                code=code,
                description=description,
                category=ICD_CATEGORY,
                is_active=True,
            )
        )
        counts.created_("icd_codes")
    await db.flush()


async def ensure_audit(db: AsyncSession, counts: Counts, users: dict[str, User]) -> None:
    """Write the demo audit trail into audit_events.

    Only audit_events is seeded, on purpose. audit_logs is the compliance
    ledger and revision 003 enforces append-only on it with a database trigger
    (UPDATE and DELETE raise), and audit_logs.hospital_id is ON DELETE RESTRICT.
    A single demo row there would make the demo hospital impossible to remove
    again, so demo data stays out of the ledger. /api/v1/audit/events, which the
    admin audit screen reads, comes from audit_events.
    """
    first_event_id = sid(f"audit:{DEMO_AUDIT[0][0]}")
    legacy_exists = await db.execute(select(AuditEvent.id).where(AuditEvent.event_id == first_event_id))
    if legacy_exists.scalar_one_or_none() is None:
        previous_hash = (
            await db.execute(select(AuditEvent.event_hash).order_by(AuditEvent.id.desc()).limit(1))
        ).scalar_one_or_none()
        for key, action, resource_type, actor_key, rationale, details in DEMO_AUDIT:
            actor = users[actor_key]
            # Hash the naive UTC string, which is what verify_chain() rebuilds
            # from the stored value, but store an aware UTC datetime so the
            # round trip through timestamptz is exact on any host timezone.
            timestamp = datetime.now(UTC)
            payload = {
                "action": action,
                "resource_type": resource_type,
                "resource_id": None,
                "actor_id": str(actor.id),
                "actor_email": actor.email,
                "timestamp": timestamp.replace(tzinfo=None).isoformat(),
            }
            event_hash = compute_event_hash(previous_hash, payload)
            db.add(
                AuditEvent(
                    event_id=sid(f"audit:{key}"),
                    actor_id=actor.id,
                    actor_email=actor.email,
                    action=action,
                    resource_type=resource_type,
                    resource_id=None,
                    details={"seed": MARKER, **details},
                    ip_address=None,
                    previous_hash=previous_hash,
                    event_hash=event_hash,
                    timestamp=timestamp,
                )
            )
            await db.flush()
            previous_hash = event_hash
            counts.created_("audit_events")
    else:
        counts.skipped_("audit_events", len(DEMO_AUDIT))


# --------------------------------------------------------------------------
# Reset
# --------------------------------------------------------------------------


async def _reset_legacy_audit_events(db: AsyncSession) -> tuple[int, int]:
    """Delete demo rows from the legacy global chain, tail first.

    audit_events is one global SHA-256 chain: every row hashes the row before it.
    Removing a row from the middle would invalidate the chain for every entry
    after it, and repairing that means rewriting rows this script did not create.
    So only the demo entries that still sit at the tail are removed, and any that
    real activity was appended on top of are left behind (and reported).
    """
    demo_event_ids = {sid(f"audit:{entry[0]}") for entry in DEMO_AUDIT}
    rows = (await db.execute(select(AuditEvent.id, AuditEvent.event_id).order_by(AuditEvent.id))).all()
    if not rows:
        return 0, 0
    last_foreign = max((row.id for row in rows if row.event_id not in demo_event_ids), default=0)
    removable = [row.id for row in rows if row.event_id in demo_event_ids and row.id > last_foreign]
    remaining = len([row for row in rows if row.event_id in demo_event_ids]) - len(removable)
    if removable:
        await db.execute(delete(AuditEvent).where(AuditEvent.id.in_(removable)))
    return len(removable), remaining


async def reset(db: AsyncSession) -> dict[str, int]:
    hospital = await db.get(Hospital, HOSPITAL_ID)
    if hospital is not None and hospital.name != HOSPITAL_NAME:
        raise SystemExit(
            f"Refusing to reset: hospital {HOSPITAL_ID} is named {hospital.name!r}, "
            f"not {HOSPITAL_NAME!r}. That row was not created by this script."
        )

    demo_user_ids = [demo.id for demo in DEMO_USERS]
    demo_emails = [demo.email for demo in DEMO_USERS]
    removed: dict[str, int] = {}

    async def run(label: str, statement) -> None:
        result = await db.execute(statement)
        count = result.rowcount or 0
        if count:
            removed[label] = removed.get(label, 0) + count

    ledger_entries = (
        await db.execute(select(func.count()).select_from(AuditLog).where(AuditLog.hospital_id == HOSPITAL_ID))
    ).scalar_one() or 0

    removed_events, left_events = await _reset_legacy_audit_events(db)
    if removed_events:
        removed["audit_events"] = removed_events

    demo_profile_ids = select(Patient.id).where(
        (Patient.hospital_id == HOSPITAL_ID) | (Patient.user_id.in_(demo_user_ids))
    )
    await run(
        "telemedicine_sessions",
        delete(TelemedicineSession).where(TelemedicineSession.hospital_id == HOSPITAL_ID),
    )
    await run(
        "medical_record_versions",
        delete(MedicalRecordVersion).where(
            MedicalRecordVersion.record_id.in_(
                select(MedicalRecord.id).where(
                    (MedicalRecord.hospital_id == HOSPITAL_ID)
                    | (MedicalRecord.patient_id.in_(demo_user_ids))
                )
            )
        ),
    )
    await run(
        "medical_records",
        delete(MedicalRecord).where(
            (MedicalRecord.hospital_id == HOSPITAL_ID) | (MedicalRecord.patient_id.in_(demo_user_ids))
        ),
    )
    await run(
        "appointments",
        delete(Appointment).where(
            (Appointment.hospital_id == HOSPITAL_ID)
            | (Appointment.patient_id.in_(demo_user_ids))
            | (Appointment.doctor_id.in_(demo_user_ids))
        ),
    )
    await run(
        "vitals",
        delete(VitalSigns).where(
            (VitalSigns.hospital_id == HOSPITAL_ID) | (VitalSigns.user_id.in_(demo_user_ids))
        ),
    )
    await run(
        "consent_versions",
        delete(ConsentVersion).where(
            ConsentVersion.consent_id.in_(
                select(Consent.id).where(
                    (Consent.patient_id.in_(demo_user_ids))
                    | (Consent.granted_by.in_(demo_user_ids))
                    | (Consent.patient_profile_id.in_(demo_profile_ids))
                )
            )
        ),
    )
    await run(
        "consents",
        delete(Consent).where(
            (Consent.patient_id.in_(demo_user_ids))
            | (Consent.granted_by.in_(demo_user_ids))
            | (Consent.patient_profile_id.in_(demo_profile_ids))
        ),
    )
    await run(
        "patients",
        delete(Patient).where(
            (Patient.hospital_id == HOSPITAL_ID) | (Patient.user_id.in_(demo_user_ids))
        ),
    )

    # A user referenced by audit_logs cannot be deleted: the ledger is
    # append-only, so the ON DELETE SET NULL on audit_logs.actor_id would be an
    # UPDATE and the trigger refuses it. Any login with a demo account writes
    # such a row. Those accounts are deactivated and their password replaced
    # instead, so the row stays as an inert actor reference.
    referenced = set(
        (
            await db.execute(
                select(AuditLog.actor_id)
                .where(AuditLog.actor_id.in_(demo_user_ids))
                .distinct()
            )
        )
        .scalars()
        .all()
    )
    if referenced:
        kept = [demo.id for demo in DEMO_USERS if demo.id in referenced]
        await db.execute(
            delete(Session).where(Session.user_id.in_(kept))
        )
        for user_id in kept:
            user = await db.get(User, user_id)
            if user is None:
                continue
            user.is_active = False
            user.hospital_id = None
            user.mfa_enabled = False
            user.mfa_secret = None
            user.locked_until = None
            user.failed_login_attempts = 0
            user.password_hash = hash_password(uuid.uuid4().hex + uuid.uuid4().hex)
        removed["users_deactivated"] = len(kept)
        await db.flush()
    user_delete = delete(User).where((User.id.in_(demo_user_ids)) | (User.email.in_(demo_emails)))
    if referenced:
        user_delete = user_delete.where(User.id.notin_(referenced))
    await run("users", user_delete)
    await run("icd_codes", delete(IcdCode).where(IcdCode.category == ICD_CATEGORY))

    # audit_logs is append-only (trigger in revision 003) and references the
    # hospital with ON DELETE RESTRICT, so a tenant that has audited activity
    # can never be deleted. Keep the row in that case and say so, rather than
    # failing the whole reset or reaching for the trigger.
    if ledger_entries:
        if hospital is not None and hospital.is_active:
            hospital.is_active = False
            removed["hospitals_deactivated"] = 1
        removed["audit_logs_kept"] = ledger_entries
    else:
        await run("hospitals", delete(Hospital).where(Hospital.id == HOSPITAL_ID))

    if left_events:
        removed["audit_events_left_in_place"] = left_events
    return removed


# --------------------------------------------------------------------------
# Reporting
# --------------------------------------------------------------------------


def _print_counts(counts: Counts) -> None:
    def render(bucket: dict[str, int]) -> str:
        if not bucket:
            return "  (nothing)"
        return "\n".join(f"  {table:<22} {amount:>3}" for table, amount in sorted(bucket.items()))

    print("\nCreated:")
    print(render(counts.created))
    print("\nRefreshed:")
    print(render(counts.updated))
    print("\nAlready present:")
    print(render(counts.skipped))


def _print_credentials(with_mfa: bool) -> None:
    print("\nDemo credentials (synthetic accounts, fixed passwords - demo use only):")
    print(f"  {'Role':<10} {'Email':<30} {'Password':<18} MFA")
    for demo in DEMO_USERS:
        mfa = "enabled (fixed TOTP)" if with_mfa else "disabled"
        print(f"  {demo.role.value:<10} {demo.email:<30} {demo.password:<18} {mfa}")
    if with_mfa:
        print(f"\n  TOTP secret for every demo login: {DEMO_TOTP_SECRET}")
        print("  Add it to any authenticator app as a time-based (TOTP) account.")
    else:
        print(
            "\n  Note: the API requires MFA for the admin and provider roles"
            " (app/middleware/auth.py, require_role), so the admin demo login can"
            " authenticate but will get 403 on staff endpoints until MFA is on."
            " Use --with-mfa to seed MFA-enabled logins."
        )
    print("\n  Sign in at the app's /login page, or POST /api/v1/auth/login with")
    print('  {"email": "...", "password": "..."}.')


def _print_reset(removed: dict[str, int]) -> None:
    print("\nRemoved:")
    if not removed:
        print("  (nothing - no demo data found)")
        return
    for table, amount in sorted(removed.items()):
        print(f"  {table:<26} {amount:>4}")
    if "audit_events_left_in_place" in removed:
        print(
            "\n  Note: some demo audit_events were kept because newer entries were"
            " appended after them in the legacy hash chain; deleting them would"
            " invalidate that chain. They are inert demo rows."
        )
    if "users_deactivated" in removed:
        print(
            "\n  Note: some demo logins were deactivated instead of deleted because"
            " the append-only audit ledger references them as actors. Their"
            " passwords were replaced with random values, so they cannot be used."
        )


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------


async def run(args: argparse.Namespace) -> int:
    environment = (settings.environment or "").strip().lower()
    if environment in {"production", "staging", "prod"} and not args.force:
        print(
            f"Refusing to seed demo data with ENVIRONMENT={environment}. "
            "Pass --force only on a throwaway demo deployment.",
            file=sys.stderr,
        )
        return 2

    print(f"UnityCare demo seed ({MARKER})")
    print(f"Database: {_describe_db()}")

    async with async_session() as db:
        try:
            if args.reset:
                removed = await reset(db)
                await db.commit()
                print(f"\nReset complete for demo hospital {HOSPITAL_ID}.")
                _print_reset(removed)
                return 0

            counts = Counts()
            hospital = await ensure_hospital(db, counts)
            users = await ensure_users(db, counts, args.with_mfa)
            patients = await ensure_patients(db, counts, users)
            await ensure_consents(db, counts, users, patients)
            await ensure_vitals(db, counts, users)
            await ensure_appointments(db, counts, users)
            await ensure_records(db, counts, users)
            await ensure_icd_codes(db, counts)
            await ensure_audit(db, counts, users)
            await db.commit()
        except Exception:
            await db.rollback()
            raise

    print(f"\nHospital: {hospital.name} ({hospital.id})")
    print(f"Patients: {len(patients)}  Demo logins: {len(DEMO_USERS)}")
    _print_counts(counts)
    _print_credentials(args.with_mfa)
    print("\nTo remove this data again: python -m scripts.seed_demo --reset")
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Seed synthetic UnityCare demo data (idempotent).",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Remove the rows this script created and nothing else.",
    )
    parser.add_argument(
        "--with-mfa",
        action="store_true",
        help=(
            "Seed the staff demo logins with MFA enabled and a fixed, documented "
            "TOTP secret. Needed because the API refuses admin/provider roles "
            "without MFA; the default is MFA disabled."
        ),
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Allow running against ENVIRONMENT=production or staging.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    return asyncio.run(run(parse_args(argv)))


if __name__ == "__main__":
    raise SystemExit(main())
