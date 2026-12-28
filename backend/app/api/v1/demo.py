"""Public, read-only views of the demo ledger and the consent register.

Both endpoints answer without a token, so they exist only when
PUBLIC_TRUST_PAGE is on: a hospital installation must never serve its ledger or
its consent register to an anonymous visitor. The flag is the whole boundary,
which is why it defaults to off and why a closed installation answers 404
rather than 403 - the route simply is not there.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.models.consent import Consent
from app.services.audit import AuditService

router = APIRouter(prefix="/demo", tags=["Demo"])

LEDGER_LIMIT = 25
CONSENT_LIMIT = 100


def require_public_trust_page() -> None:
    if not settings.public_trust_page:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")


@router.get("/ledger")
async def get_demo_ledger(db: AsyncSession = Depends(get_db)):
    """The seeded audit trail, newest first, with its chain verdict."""
    require_public_trust_page()
    service = AuditService(db)
    events, _total = await service.get_events(limit=LEDGER_LIMIT)
    return {
        "chain_valid": await service.verify_chain(),
        "events": [
            {
                "action": event.action,
                "resource_type": event.resource_type,
                "resource_id": event.resource_id,
                "actor_email": event.actor_email,
                "timestamp": event.timestamp,
                "event_hash": event.event_hash,
                "previous_hash": event.previous_hash,
            }
            for event in events
        ],
    }


@router.get("/consents")
async def get_demo_consents(db: AsyncSession = Depends(get_db)):
    """Consent register without patient identity.

    Consents carry no hospital column (see app/models/consent.py), so this is
    the installation's register; PUBLIC_TRUST_PAGE is what keeps a hospital
    installation from ever reaching it.
    """
    require_public_trust_page()
    rows = (
        await db.execute(select(Consent).order_by(Consent.created_at.desc()).limit(CONSENT_LIMIT))
    ).scalars().all()
    return [
        {
            "purpose": consent.purpose.value,
            "status": consent.status.value,
            "jurisdiction": consent.jurisdiction,
            "version": consent.version,
            "created_at": consent.created_at,
            "expires_at": consent.expires_at,
        }
        for consent in rows
    ]
