"""Offline licence enforcement for on-premise deployments.

Design constraints, and why each one is there:

- No network calls, ever. Hospital deployments sit behind firewalls that block
  outbound traffic, so verification is local: an Ed25519 signature over the
  canonical JSON payload, checked against a public key baked into the build.
- The licence binds to a deployment fingerprint built from the machine id, the
  hostname and a random seed stored in the database. Copying the licence file
  to a second installation changes at least one of those, so the signature no
  longer matches that deployment.
- A hospital must never go dark over a billing dispute. An expired licence keeps
  working for LICENCE_GRACE_DAYS (30 by default), and every check is written to
  the audit log so both sides can see exactly what happened and when.
- Every outcome carries a message in Arabic and English saying what to send to
  support, because the person reading it is a hospital IT administrator.
"""

import asyncio
import base64
import hashlib
import json
import logging
import os
import socket
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.config import settings as default_settings
from app.models.licensing import DeploymentIdentity, new_seed
from app.services.audit import AuditService, canonical_json

logger = logging.getLogger("unitycare.licence")

LICENCE_FORMAT = "unitycare-licence/1"
REQUIRED_FIELDS = (
    "licence_id",
    "customer",
    "hospital",
    "edition",
    "beds",
    "sites",
    "issued_at",
    "expires_at",
    "fingerprint",
)

STATE_UNLICENSED = "unlicensed"
STATE_VALID = "valid"
STATE_GRACE = "grace"
STATE_EXPIRED = "expired"
STATE_FINGERPRINT_MISMATCH = "fingerprint_mismatch"
STATE_INVALID_SIGNATURE = "invalid_signature"
STATE_INVALID_FORMAT = "invalid_format"
STATE_MISSING = "missing"
STATE_NO_PUBLIC_KEY = "no_public_key"
STATE_SITE_LIMIT = "site_limit_exceeded"

# (Arabic, English). Written for an IT administrator, not a developer: each one
# says what happened and what to send to support.
MESSAGES = {
    STATE_MISSING: (
        "ملف الترخيص غير موجود على هذا التركيب. ابعت بصمة التركيب الظاهرة في صفحة حالة الترخيص لفريق الدعم لاستلام الملف.",
        "Licence file not found on this deployment. Send the deployment fingerprint shown on the licence status page to support to receive your licence file.",
    ),
    STATE_INVALID_FORMAT: (
        "ملف الترخيص تالف أو ناقص. ابعت الملف وبصمة التركيب لفريق الدعم لاستلام نسخة سليمة.",
        "The licence file is malformed or incomplete. Send the file and the deployment fingerprint to support for a replacement.",
    ),
    STATE_INVALID_SIGNATURE: (
        "توقيع ملف الترخيص غير صحيح، أو الملف اتعدّل بعد الإصدار. ابعت الملف وبصمة التركيب لفريق الدعم.",
        "The licence signature is invalid, or the file was modified after issue. Send the file and the deployment fingerprint to support.",
    ),
    STATE_NO_PUBLIC_KEY: (
        "المفتاح العام للترخيص غير مضبوط في إعدادات هذا التركيب. ابعت بصمة التركيب لفريق الدعم.",
        "No licence public key is configured on this deployment. Send the deployment fingerprint to support.",
    ),
    STATE_FINGERPRINT_MISMATCH: (
        "الترخيص صادر لتركيب تاني. ابعت بصمة التركيب الحالية لفريق الدعم لاستلام ترخيص مطابق.",
        "This licence was issued for a different deployment. Send this deployment's fingerprint to support for a matching licence.",
    ),
    STATE_EXPIRED: (
        "انتهت صلاحية الترخيص من أكتر من مدة السماح، والتشغيل متوقف. ابعت بصمة التركيب لفريق الدعم للتجديد.",
        "The licence expired beyond the grace period and the system will not start. Send the deployment fingerprint to support to renew.",
    ),
    STATE_GRACE: (
        "انتهت صلاحية الترخيص، والنظام شغّال في مدة السماح. جدّد الترخيص قبل انتهاء المدة.",
        "The licence has expired and the system is running inside the grace period. Renew before the grace period ends.",
    ),
    STATE_SITE_LIMIT: (
        "عدد المواقع في هذا التركيب أكبر من عدد المواقع في الترخيص. ابعت بصمة التركيب لفريق الدعم لتوسيع الترخيص.",
        "This deployment has more sites than the licence allows. Send the deployment fingerprint to support to extend the licence.",
    ),
    STATE_VALID: (
        "الترخيص ساري.",
        "The licence is valid.",
    ),
    STATE_UNLICENSED: (
        "مفيش ترخيص مضبوط على هذا التركيب، والتشغيل مسموح لأن وضع الإنتاج غير مفعّل.",
        "No licence is configured on this deployment; it runs because enforcement is off outside production.",
    ),
}


class LicenceError(Exception):
    """Raised when a licence must stop the deployment from starting."""

    def __init__(self, check: "LicenceCheck"):
        self.check = check
        super().__init__(f"[{check.state}] {check.message_en} / {check.message_ar}")


@dataclass(frozen=True)
class LicenceCheck:
    state: str
    allowed: bool
    in_grace: bool = False
    days_remaining: int | None = None
    fingerprint: str | None = None
    payload: dict = field(default_factory=dict)
    message_ar: str = ""
    message_en: str = ""

    @property
    def is_valid(self) -> bool:
        return self.state == STATE_VALID


def _messages(state: str, settings: Settings) -> tuple[str, str]:
    arabic, english = MESSAGES.get(state, MESSAGES[STATE_INVALID_FORMAT])
    contact = (settings.licence_support_contact or "").strip()
    if contact:
        arabic = f"{arabic} للتواصل: {contact}"
        english = f"{english} Contact: {contact}"
    return arabic, english


def _check(state: str, *, allowed: bool, settings: Settings, **kwargs) -> LicenceCheck:
    arabic, english = _messages(state, settings)
    return LicenceCheck(state=state, allowed=allowed, message_ar=arabic, message_en=english, **kwargs)


def enforcement_enabled(settings: Settings | None = None) -> bool:
    settings = settings or default_settings
    if settings.licence_enforce is not None:
        # Explicit opt-in/opt-out always wins, so a hosted deployment can run
        # without a licence file while on-premise builds keep the default gate.
        return settings.licence_enforce
    return settings.environment.strip().lower() in {"production", "staging"}


# --------------------------------------------------------------------------
# Deployment fingerprint
# --------------------------------------------------------------------------

def machine_id() -> str:
    """Stable machine identity. Empty when the platform does not expose one."""
    for candidate in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
        try:
            value = Path(candidate).read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if value:
            return value
    if os.name == "nt":  # the offline Windows package
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography") as key:
                value, _ = winreg.QueryValueEx(key, "MachineGuid")
                if value:
                    return str(value)
        except (OSError, ImportError):
            pass
    return ""


async def deployment_seed(db: AsyncSession) -> str:
    """Read or create the single deployment seed row."""
    existing = await db.get(DeploymentIdentity, 1)
    if existing is not None:
        return existing.seed
    seed = new_seed()
    try:
        async with db.begin_nested():
            db.add(DeploymentIdentity(id=1, seed=seed))
            await db.flush()
    except IntegrityError:
        # Another worker won the first-start race; use its seed.
        existing = await db.get(DeploymentIdentity, 1)
        if existing is None:
            raise
        return existing.seed
    return seed


def host_identity(environ: dict | None = None) -> tuple[str, str]:
    """Return (platform, host material) used to build the deployment fingerprint.

    On-premise the material is machine-id and hostname, exactly as before, so a
    fingerprint issued against an earlier build stays valid.

    A serverless platform gives every deployment a new container hostname and no
    machine-id, so a fingerprint built from those changes on every deploy and a
    licence would break each time the code ships. There we use the platform's own
    stable identifier instead: the Vercel project (plus team) that hosts the
    deployment. The database seed still comes from the database, so a hosted
    licence is bound to one project and one database, and it still cannot be
    copied to another machine.

    LICENCE_HOST_ID overrides both, for any other host where the customer can
    give a stable identifier.
    """
    env = os.environ if environ is None else environ
    override = (env.get("LICENCE_HOST_ID") or "").strip()
    if override:
        return "custom", "custom:" + override

    if (env.get("VERCEL") or "").strip():
        project = (env.get("VERCEL_PROJECT_ID") or "").strip()
        team = (env.get("VERCEL_TEAM_ID") or "").strip()
        if project:
            return "vercel", "vercel:" + project + (":" + team if team else "")
        # Vercel without a project id: there is no stable identity to bind to,
        # so fall back to the on-premise material and say so loudly.
        logger.warning(
            "VERCEL is set but VERCEL_PROJECT_ID is not; the licence fingerprint "
            "will follow the container hostname and change on every deployment. "
            "Set LICENCE_HOST_ID or VERCEL_PROJECT_ID."
        )
        return "vercel-unidentified", f"{machine_id() or 'no-machine-id'}|{socket.gethostname()}"

    return "on-premise", f"{machine_id() or 'no-machine-id'}|{socket.gethostname()}"


async def deployment_fingerprint(db: AsyncSession) -> str:
    _, identity = host_identity()
    material = "|".join((identity, await deployment_seed(db)))
    return "sha256:" + hashlib.sha256(material.encode("utf-8")).hexdigest()


async def site_count(db: AsyncSession) -> int | None:
    """Active hospitals in this deployment, used to check the site limit."""
    try:
        from app.models.medical import Hospital

        result = await db.execute(select(Hospital).where(Hospital.is_active.is_(True)))
        return len(list(result.scalars().all()))
    except Exception:  # table absent on a very early start
        return None


# --------------------------------------------------------------------------
# Signing and verification
# --------------------------------------------------------------------------

def public_key_from_base64(value: str) -> Ed25519PublicKey:
    raw = base64.b64decode(value.strip(), validate=True)
    if len(raw) != 32:
        raise ValueError("Ed25519 public key must be 32 bytes")
    return Ed25519PublicKey.from_public_bytes(raw)


def public_key_to_base64(key: Ed25519PrivateKey | Ed25519PublicKey) -> str:
    public = key.public_key() if isinstance(key, Ed25519PrivateKey) else key
    from cryptography.hazmat.primitives import serialization

    raw = public.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode("ascii")


def sign_payload(payload: dict, private_key: Ed25519PrivateKey) -> dict:
    """Return the envelope written to a .licence file."""
    validate_payload(payload)
    signature = private_key.sign(canonical_json(payload).encode("utf-8"))
    return {
        "format": LICENCE_FORMAT,
        "algorithm": "Ed25519",
        "key_id": hashlib.sha256(public_key_to_base64(private_key).encode("ascii")).hexdigest()[:16],
        "payload": payload,
        "signature": base64.b64encode(signature).decode("ascii"),
    }


def validate_payload(payload: dict) -> None:
    missing = [name for name in REQUIRED_FIELDS if name not in payload]
    if missing:
        raise ValueError(f"licence payload is missing: {', '.join(missing)}")
    for name in ("issued_at", "expires_at"):
        try:
            date.fromisoformat(str(payload[name]))
        except ValueError as exc:
            raise ValueError(f"licence field {name} must be an ISO date (YYYY-MM-DD)") from exc
    for name in ("beds", "sites"):
        try:
            int(payload[name])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"licence field {name} must be a number") from exc


def verify_envelope(envelope: dict, public_key_b64: str, settings: Settings) -> LicenceCheck | dict:
    """Verify the signature. Returns the payload, or a failed LicenceCheck."""
    if not isinstance(envelope, dict) or not isinstance(envelope.get("payload"), dict):
        return _check(STATE_INVALID_FORMAT, allowed=False, settings=settings)
    signature = envelope.get("signature")
    if not isinstance(signature, str):
        return _check(STATE_INVALID_FORMAT, allowed=False, settings=settings)
    try:
        key = public_key_from_base64(public_key_b64)
        raw_signature = base64.b64decode(signature, validate=True)
    except (ValueError, TypeError):
        return _check(STATE_INVALID_FORMAT, allowed=False, settings=settings)
    payload = envelope["payload"]
    try:
        key.verify(raw_signature, canonical_json(payload).encode("utf-8"))
    except InvalidSignature:
        return _check(STATE_INVALID_SIGNATURE, allowed=False, settings=settings, payload=payload)
    try:
        validate_payload(payload)
    except ValueError:
        return _check(STATE_INVALID_FORMAT, allowed=False, settings=settings, payload=payload)
    return payload


# --------------------------------------------------------------------------
# Evaluation
# --------------------------------------------------------------------------

def evaluate(
    payload: dict,
    *,
    fingerprint: str,
    settings: Settings | None = None,
    today: date | None = None,
    sites_in_use: int | None = None,
) -> LicenceCheck:
    """Apply the policy to an already-verified payload. Pure, so it is testable."""
    settings = settings or default_settings
    today = today or datetime.now(UTC).date()

    licensed_fingerprint = str(payload.get("fingerprint", "")).strip()
    if licensed_fingerprint and licensed_fingerprint != fingerprint:
        return _check(STATE_FINGERPRINT_MISMATCH, allowed=False, settings=settings,
                      fingerprint=fingerprint, payload=payload)

    licensed_sites = int(payload["sites"])
    if licensed_sites and sites_in_use is not None and sites_in_use > licensed_sites:
        return _check(STATE_SITE_LIMIT, allowed=False, settings=settings,
                      fingerprint=fingerprint, payload=payload)

    expires_at = date.fromisoformat(str(payload["expires_at"]))
    days_remaining = (expires_at - today).days
    if days_remaining >= 0:
        return _check(STATE_VALID, allowed=True, settings=settings, days_remaining=days_remaining,
                      fingerprint=fingerprint, payload=payload)

    if abs(days_remaining) <= settings.licence_grace_days:
        return _check(STATE_GRACE, allowed=True, in_grace=True, settings=settings,
                      days_remaining=days_remaining, fingerprint=fingerprint, payload=payload)

    return _check(STATE_EXPIRED, allowed=False, settings=settings, days_remaining=days_remaining,
                  fingerprint=fingerprint, payload=payload)


async def check(
    db: AsyncSession,
    *,
    settings: Settings | None = None,
    required: bool | None = None,
    today: date | None = None,
    sites_in_use: int | None = None,
) -> LicenceCheck:
    """Full check: fingerprint, file, signature, dates, limits. Audited.

    `allowed` means "this deployment may run". When enforcement is off the state is
    still reported, but the deployment is never blocked.
    """
    settings = settings or default_settings
    if required is None:
        required = enforcement_enabled(settings)
    fingerprint = await deployment_fingerprint(db)
    if sites_in_use is None:
        sites_in_use = await site_count(db)

    result = _load_and_verify(settings, fingerprint, required=required, today=today, sites_in_use=sites_in_use)
    if not required and not result.allowed:
        # A deployment that does not enforce licensing keeps running; the state is
        # still reported (and audited) so support can see what is wrong.
        result = replace(result, allowed=True)
    await _audit(db, result)
    return result


def _load_and_verify(
    settings: Settings,
    fingerprint: str,
    *,
    required: bool,
    today: date | None,
    sites_in_use: int | None,
) -> LicenceCheck:
    if not settings.licence_file:
        return _check(STATE_MISSING if required else STATE_UNLICENSED, allowed=not required,
                      settings=settings, fingerprint=fingerprint)
    path = Path(settings.licence_file)
    if not path.is_file():
        return _check(STATE_MISSING, allowed=False, settings=settings, fingerprint=fingerprint)
    try:
        envelope = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _check(STATE_INVALID_FORMAT, allowed=False, settings=settings, fingerprint=fingerprint)
    if not settings.licence_public_key:
        return _check(STATE_NO_PUBLIC_KEY, allowed=False, settings=settings, fingerprint=fingerprint)
    verified = verify_envelope(envelope, settings.licence_public_key, settings)
    if isinstance(verified, LicenceCheck):
        return replace(verified, fingerprint=verified.fingerprint or fingerprint)
    return evaluate(verified, fingerprint=fingerprint, settings=settings, today=today, sites_in_use=sites_in_use)


async def _audit(db: AsyncSession, result: LicenceCheck) -> None:
    """Every check is recorded, including the ones that pass."""
    try:
        payload = result.payload or {}
        await AuditService(db).log_event(
            "licence.check",
            "licence",
            actor_role="system",
            resource_id=str(payload.get("licence_id") or result.state),
            details={
                "state": result.state,
                "allowed": result.allowed,
                "in_grace": result.in_grace,
                "days_remaining": result.days_remaining,
                "fingerprint": result.fingerprint,
                "customer": payload.get("customer"),
                "edition": payload.get("edition"),
                "expires_at": payload.get("expires_at"),
            },
            human_readable_rationale=f"Licence check: {result.state} ({result.message_en})",
        )
    except Exception:
        # A licensing problem must never take down an otherwise healthy request.
        logger.exception("Failed to write licence check to the audit log")


def status_payload(result: LicenceCheck) -> dict:
    payload = result.payload or {}
    return {
        "state": result.state,
        "allowed": result.allowed,
        "in_grace": result.in_grace,
        "days_remaining": result.days_remaining,
        "fingerprint": result.fingerprint,
        "platform": host_identity()[0],
        "licence_id": payload.get("licence_id"),
        "customer": payload.get("customer"),
        "hospital": payload.get("hospital"),
        "edition": payload.get("edition"),
        "beds": payload.get("beds"),
        "sites": payload.get("sites"),
        "issued_at": payload.get("issued_at"),
        "expires_at": payload.get("expires_at"),
        "message_ar": result.message_ar,
        "message_en": result.message_en,
        "checked_at": datetime.now(UTC).isoformat(),
    }


# --------------------------------------------------------------------------
# Startup and daily checks
# --------------------------------------------------------------------------

async def verify_at_startup(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    settings: Settings | None = None,
    today: date | None = None,
) -> LicenceCheck:
    """Run the check once at boot. Raises LicenceError when the app must not start."""
    settings = settings or default_settings
    required = enforcement_enabled(settings)
    async with session_factory() as db:
        result = await check(db, settings=settings, required=required, today=today)
        await db.commit()

    if required and not result.allowed:
        logger.critical(
            "Licence check failed (%s): %s / %s", result.state, result.message_en, result.message_ar
        )
        raise LicenceError(result)
    if result.in_grace:
        logger.warning("Licence is in its grace period: %s / %s", result.message_en, result.message_ar)
    return result


async def run_daily_checks(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    settings: Settings | None = None,
    interval_seconds: int | None = None,
) -> None:
    """Re-check on a timer so a renewal dropped in place takes effect without a restart."""
    settings = settings or default_settings
    interval = interval_seconds or settings.licence_check_interval_seconds
    while True:
        await asyncio.sleep(interval)
        try:
            async with session_factory() as db:
                result = await check(db, settings=settings)
                await db.commit()
            if not result.allowed:
                logger.critical(
                    "Licence check failed while running (%s): %s / %s",
                    result.state,
                    result.message_en,
                    result.message_ar,
                )
            elif result.in_grace:
                logger.warning("Licence is in its grace period: %s / %s", result.message_en, result.message_ar)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Scheduled licence check failed")
