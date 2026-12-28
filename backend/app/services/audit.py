import hashlib
import json
import uuid
from datetime import UTC, datetime

from sqlalchemy import desc, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit import AuditEvent, AuditLog, TeosAnchorReceipt
from app.utils.hashing import compute_event_hash


def canonical_json(value: dict) -> str:
    """Stable UTF-8 JSON; datetimes are normalized to UTC ISO-8601 with Z."""
    def normalize(item):
        if isinstance(item, datetime):
            dt = item.replace(tzinfo=UTC) if item.tzinfo is None else item.astimezone(UTC)
            return dt.isoformat(timespec="microseconds").replace("+00:00", "Z")
        if isinstance(item, uuid.UUID):
            return str(item)
        if isinstance(item, dict):
            return {str(k): normalize(v) for k, v in item.items()}
        if isinstance(item, (list, tuple)):
            return [normalize(v) for v in item]
        return item
    return json.dumps(normalize(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_audit_hash(payload: dict, prev_hash: str | None) -> str:
    envelope = {"prev_hash": prev_hash, "entry": payload}
    return hashlib.sha256(canonical_json(envelope).encode("utf-8")).hexdigest()


def _audit_payload(*, sequence_num, timestamp, hospital_id, actor_id, actor_role, action,
                   resource_type, resource_id, input_hash, rule_path, model_version,
                   human_readable_rationale):
    return {
        "sequence_num": sequence_num, "timestamp": timestamp, "hospital_id": hospital_id,
        "actor_id": actor_id, "actor_role": actor_role, "action": action,
        "resource_type": resource_type, "resource_id": resource_id, "input_hash": input_hash,
        "rule_path": rule_path or [], "model_version": model_version,
        "human_readable_rationale": human_readable_rationale,
    }


async def log_audit_entry(db: AsyncSession, *, hospital_id, actor_id, actor_role: str,
                          action: str, resource_type: str, resource_id: str | None = None,
                          input_data=None, rule_path=None, model_version: str | None = None,
                          human_readable_rationale: str = "Sensitive action recorded.",
                          enqueue_anchor: bool = True) -> AuditLog:
    """Append one per-hospital entry; PostgreSQL transaction advisory lock serializes writers."""
    if db.bind and db.bind.dialect.name == "postgresql":
        tenant_lock_key = str(hospital_id or "00000000-0000-0000-0000-000000000000")
        await db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:tenant_key, 0))"), {"tenant_key": tenant_lock_key})
    sequence_query = select(func.max(AuditLog.sequence_num))
    previous_query = select(AuditLog.entry_hash).order_by(AuditLog.sequence_num.desc()).limit(1)
    if hospital_id is None:
        sequence_query = sequence_query.where(AuditLog.hospital_id.is_(None))
        previous_query = previous_query.where(AuditLog.hospital_id.is_(None))
    else:
        sequence_query = sequence_query.where(AuditLog.hospital_id == hospital_id)
        previous_query = previous_query.where(AuditLog.hospital_id == hospital_id)
    sequence_num = (await db.execute(sequence_query)).scalar_one() or 0
    prev_hash = (await db.execute(previous_query)).scalar_one_or_none()
    timestamp = datetime.now(UTC)
    input_hash = hashlib.sha256(canonical_json(input_data if input_data is not None else {}).encode("utf-8")).hexdigest()
    payload = _audit_payload(sequence_num=sequence_num + 1, timestamp=timestamp, hospital_id=hospital_id,
        actor_id=actor_id, actor_role=actor_role, action=action, resource_type=resource_type,
        resource_id=resource_id, input_hash=input_hash, rule_path=rule_path,
        model_version=model_version, human_readable_rationale=human_readable_rationale)
    entry = AuditLog(id=uuid.uuid4(), **payload, prev_hash=prev_hash, entry_hash=compute_audit_hash(payload, prev_hash))
    db.add(entry)
    await db.flush()
    if enqueue_anchor:
        db.add(TeosAnchorReceipt(audit_log_id=entry.id, status="PENDING", attempts=0, next_retry_at=timestamp))
        await db.flush()
    return entry


async def verify_audit_chain(db: AsyncSession, hospital_id) -> bool:
    stmt = select(AuditLog).where(AuditLog.hospital_id == hospital_id).order_by(AuditLog.sequence_num)
    if hospital_id is None:
        stmt = select(AuditLog).where(AuditLog.hospital_id.is_(None)).order_by(AuditLog.sequence_num)
    entries = list((await db.execute(stmt)).scalars().all())
    previous = None
    for expected_seq, entry in enumerate(entries, start=1):
        if entry.sequence_num != expected_seq or entry.prev_hash != previous:
            return False
        payload = _audit_payload(sequence_num=entry.sequence_num, timestamp=entry.timestamp,
            hospital_id=entry.hospital_id, actor_id=entry.actor_id, actor_role=entry.actor_role,
            action=entry.action, resource_type=entry.resource_type, resource_id=entry.resource_id,
            input_hash=entry.input_hash, rule_path=entry.rule_path, model_version=entry.model_version,
            human_readable_rationale=entry.human_readable_rationale)
        if compute_audit_hash(payload, previous) != entry.entry_hash:
            return False
        previous = entry.entry_hash
    return True


class AuditService:
    """Compatibility facade for existing API call sites plus append-only ledger writes."""
    def __init__(self, db: AsyncSession):
        self.db = db

    async def log_event(self, action, resource_type, actor_id=None, actor_email=None,
                        resource_id=None, details=None, ip_address=None, *, actor_role="unknown",
                        hospital_id=None, input_data=None, rule_path=None, model_version=None,
                        human_readable_rationale=None):
        if self.db.bind and self.db.bind.dialect.name == "postgresql":
            # One key for the whole legacy chain: a second writer waits here, then reads
            # the hash the first one wrote instead of chaining onto the same parent.
            await self.db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": 918273645})
        prev_legacy = await self._get_last_hash()
        now_legacy = datetime.now(UTC).replace(tzinfo=None)
        legacy = AuditEvent(
            event_id=uuid.uuid4(),
            actor_id=actor_id,
            actor_email=actor_email,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            details=details,
            ip_address=ip_address,
            previous_hash=prev_legacy,
            timestamp=now_legacy,
            event_hash=compute_event_hash(
                prev_legacy,
                {
                    "action": action,
                    "resource_type": resource_type,
                    "resource_id": resource_id,
                    "actor_id": str(actor_id) if actor_id else None,
                    "actor_email": actor_email,
                    "timestamp": now_legacy.isoformat(),
                },
            ),
        )
        self.db.add(legacy)
        entry = await log_audit_entry(self.db, hospital_id=hospital_id, actor_id=actor_id,
            actor_role=actor_role, action=action, resource_type=resource_type, resource_id=resource_id,
            input_data=input_data if input_data is not None else details, rule_path=rule_path,
            model_version=model_version, human_readable_rationale=human_readable_rationale or action.replace(".", " ").capitalize())
        return entry

    async def _get_last_hash(self):
        result = await self.db.execute(select(AuditEvent.event_hash).order_by(desc(AuditEvent.id)).limit(1))
        return result.scalar_one_or_none()

    async def get_events(self, skip=0, limit=50, actor_id=None, action=None, resource_type=None):
        query, count_query = select(AuditEvent), select(func.count(AuditEvent.id))
        for column, value in ((AuditEvent.actor_id, actor_id), (AuditEvent.action, action), (AuditEvent.resource_type, resource_type)):
            if value is not None:
                query, count_query = query.where(column == value), count_query.where(column == value)
        total = (await self.db.execute(count_query)).scalar_one()
        rows = (await self.db.execute(query.order_by(desc(AuditEvent.id)).offset(skip).limit(limit))).scalars().all()
        return list(rows), total

    async def verify_chain(self):
        rows = list((await self.db.execute(select(AuditEvent).order_by(AuditEvent.id))).scalars().all())
        previous = None
        for event in rows:
            payload = {"action": event.action, "resource_type": event.resource_type, "resource_id": event.resource_id,
                "actor_id": str(event.actor_id) if event.actor_id else None, "actor_email": event.actor_email,
                "timestamp": (event.timestamp.replace(tzinfo=None) if event.timestamp.tzinfo else event.timestamp).isoformat()}
            if event.previous_hash != previous or compute_event_hash(previous, payload) != event.event_hash:
                return False
            previous = event.event_hash
        return True
