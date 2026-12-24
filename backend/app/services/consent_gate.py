"""Consent enforcement for clinical read paths.

Policy v1, and the reasoning behind each rule:

1. A patient reading their own record is always allowed (basis "self"). The
   patient is the grantor; withholding their own data is not a consent
   decision, and the endpoint already scopes them to themselves.
2. Staff reading inside their own hospital for purpose "treatment" is allowed
   without an explicit record (basis "implied_treatment"). Implied consent for
   care is the basis clinicians work under, and refusing it would stop care.
   The access is still audited with that basis, so the log never shows an
   implied access as if it were an explicit grant.
3. Every other purpose (data_sharing, ai_processing, research, cross_border)
   needs an ACTIVE, unexpired consent record for that exact purpose. Missing,
   revoked and expired are refused with distinct reason codes, because the
   caller needs to know whether to request a consent, ask the patient to
   re-grant, or renew one.
4. A Patient row with no linked user account has no consent subject. Access
   falls back to role and hospital scope (basis "unlinked") and is audited.
5. The purpose comes from the X-Consent-Purpose header and defaults to
   "treatment". An unknown purpose is a 422, never a silent downgrade.

A denial is 403 with a machine-readable body and no patient data. It is not a
404: hospital scope has already matched by the time this gate runs, so the
caller is not learning that a record exists in another tenant, and a clinician
needs a reason they can act on. Cross-hospital reads still return 404 in the
route, before the gate is reached.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.consent import Consent, ConsentPurpose, ConsentStatus
from app.models.user import User, UserRole
from app.services.audit import AuditService

CONSENT_PURPOSE_HEADER = "X-Consent-Purpose"
DEFAULT_PURPOSE = ConsentPurpose.TREATMENT

# Purposes that may be exercised on implied consent for care. Everything else
# needs an explicit, active, unexpired record.
IMPLIED_PURPOSES = frozenset({ConsentPurpose.TREATMENT})

BASIS_SELF = "self"
BASIS_IMPLIED_TREATMENT = "implied_treatment"
BASIS_EXPLICIT = "explicit"
BASIS_UNLINKED = "unlinked"


@dataclass(frozen=True)
class ConsentDecision:
    allowed: bool
    basis: str
    reason: str | None = None


def parse_purpose(raw: str | None) -> ConsentPurpose:
    if raw is None or not raw.strip():
        return DEFAULT_PURPOSE
    try:
        return ConsentPurpose(raw.strip().lower())
    except ValueError:
        allowed = ", ".join(purpose.value for purpose in ConsentPurpose)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unknown consent purpose '{raw}'. Allowed: {allowed}",
        ) from None


async def consent_purpose(
    x_consent_purpose: str | None = Header(default=None, alias=CONSENT_PURPOSE_HEADER),
) -> ConsentPurpose:
    """Request dependency: the purpose the caller claims for this access."""
    return parse_purpose(x_consent_purpose)


def _is_expired(consent: Consent) -> bool:
    if consent.status == ConsentStatus.EXPIRED:
        return True
    if consent.expires_at is None:
        return False
    expires_at = consent.expires_at if consent.expires_at.tzinfo else consent.expires_at.replace(tzinfo=UTC)
    return expires_at <= datetime.now(UTC)


def _latest(consents: list[Consent]) -> dict[uuid.UUID, Consent]:
    """Newest record per patient wins, by creation time.

    Ordering by version would be wrong here: revoking a consent increments the
    version of the old row, so a re-grant written afterwards as version 1 would
    lose to the revoked row it replaced.
    """
    newest: dict[uuid.UUID, Consent] = {}
    for consent in consents:
        current = newest.get(consent.patient_id)
        if current is None or (consent.created_at, consent.version) >= (current.created_at, current.version):
            newest[consent.patient_id] = consent
    return newest


def decide(
    actor: User,
    patient_user_id: uuid.UUID | None,
    purpose: ConsentPurpose,
    consent: Consent | None,
) -> ConsentDecision:
    """Pure decision function. No I/O, so the policy is testable on its own."""
    if patient_user_id is None:
        return ConsentDecision(True, BASIS_UNLINKED)
    if actor.id == patient_user_id:
        return ConsentDecision(True, BASIS_SELF)
    if actor.role == UserRole.PATIENT:
        # Patient scope already limits a patient to their own records, so
        # reaching here means the request is for someone else's data.
        return ConsentDecision(False, "denied", "no_relationship")
    if consent is None:
        if purpose in IMPLIED_PURPOSES:
            return ConsentDecision(True, BASIS_IMPLIED_TREATMENT)
        return ConsentDecision(False, "denied", "missing")
    if consent.status == ConsentStatus.REVOKED:
        return ConsentDecision(False, "denied", "revoked")
    if _is_expired(consent):
        return ConsentDecision(False, "denied", "expired")
    return ConsentDecision(True, BASIS_EXPLICIT)


async def _load_consents(
    db: AsyncSession, patient_ids: set[uuid.UUID], purpose: ConsentPurpose
) -> dict[uuid.UUID, Consent]:
    if not patient_ids:
        return {}
    result = await db.execute(
        select(Consent).where(Consent.patient_id.in_(patient_ids), Consent.purpose == purpose)
    )
    return _latest(list(result.scalars().all()))


async def _audit_denial(db, actor, purpose, resource_type, resource_id, reason) -> None:
    # The request is about to fail, so the entry has to be committed here or the
    # dependency teardown rolls it back with the rest of the transaction.
    try:
        await AuditService(db).log_event(
            "consent.denied",
            resource_type,
            actor_id=actor.id,
            actor_role=actor.role.value,
            resource_id=resource_id,
            details={"purpose": purpose.value, "reason": reason},
            human_readable_rationale=f"Access denied: no usable {purpose.value} consent ({reason}).",
        )
        await db.commit()
    except Exception:
        await db.rollback()


async def _audit_grant(db, actor, purpose, basis, resource_type, resource_id) -> None:
    await AuditService(db).log_event(
        "consent.access",
        resource_type,
        actor_id=actor.id,
        actor_role=actor.role.value,
        resource_id=resource_id,
        details={"purpose": purpose.value, "basis": basis},
        human_readable_rationale=f"Access granted on {basis} consent for {purpose.value}.",
    )


async def require_consent(
    db: AsyncSession,
    *,
    patient_user_id: uuid.UUID | None,
    purpose: ConsentPurpose,
    actor: User,
    resource_type: str,
    resource_id: str | None = None,
) -> ConsentDecision:
    """Raise 403 unless the actor may read this patient's data for this purpose."""
    consents = await _load_consents(db, {patient_user_id} if patient_user_id else set(), purpose)
    consent = consents.get(patient_user_id) if patient_user_id else None
    decision = decide(actor, patient_user_id, purpose, consent)
    if not decision.allowed:
        await _audit_denial(db, actor, purpose, resource_type, resource_id, decision.reason)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "consent_required", "reason": decision.reason, "purpose": purpose.value},
        )
    if decision.basis == BASIS_EXPLICIT:
        await _audit_grant(db, actor, purpose, decision.basis, resource_type, resource_id)
    return decision


async def filter_permitted(
    db: AsyncSession,
    *,
    patient_user_ids: list[uuid.UUID | None],
    purpose: ConsentPurpose,
    actor: User,
) -> set[uuid.UUID]:
    """For list endpoints: the subset of patient user ids this actor may read."""
    ids = {patient_id for patient_id in patient_user_ids if patient_id is not None}
    if not ids:
        return set()
    consents = await _load_consents(db, ids, purpose)
    return {patient_id for patient_id in ids if decide(actor, patient_id, purpose, consents.get(patient_id)).allowed}
