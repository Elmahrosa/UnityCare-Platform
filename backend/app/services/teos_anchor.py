import asyncio
from datetime import datetime, timedelta, timezone
import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from app.config import settings
from app.models.audit import AuditLog, TeosAnchorReceipt
from app.services.audit import canonical_json


class TeosAnchorAdapter:
    """HTTP adapter for TEOS-compatible JSON anchor endpoints; disabled if no RPC URL."""
    def __init__(self, rpc_url: str | None = None, timeout_seconds: float = 3.0):
        self.rpc_url = rpc_url or settings.teos_rpc_url
        self.timeout_seconds = timeout_seconds

    async def submit(self, entry: AuditLog) -> str | None:
        if not self.rpc_url:
            return None
        payload = {"audit_id": str(entry.id), "hospital_id": str(entry.hospital_id) if entry.hospital_id else None,
                   "sequence_num": entry.sequence_num, "entry_hash": entry.entry_hash}
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            response = await client.post(self.rpc_url, json=payload)
            response.raise_for_status()
            body = response.json()
        tx_hash = body.get("tx_hash") or body.get("transaction_hash") or body.get("id")
        if not isinstance(tx_hash, str) or not tx_hash:
            raise ValueError("TEOS response did not contain a transaction hash")
        return tx_hash


async def process_anchor_queue(session_factory: async_sessionmaker[AsyncSession], *, adapter=None,
                               batch_size: int = 25, max_attempts: int = 8) -> int:
    """Process a bounded batch; caller schedules this worker independently of API writes."""
    adapter = adapter or TeosAnchorAdapter()
    if not adapter.rpc_url:
        return 0
    processed = 0
    async with session_factory() as db:
        now = datetime.now(timezone.utc)
        stmt = select(TeosAnchorReceipt).where(
            TeosAnchorReceipt.status.in_(["PENDING", "RETRYING"]),
            (TeosAnchorReceipt.next_retry_at.is_(None)) | (TeosAnchorReceipt.next_retry_at <= now),
        ).order_by(TeosAnchorReceipt.updated_at).limit(batch_size).with_for_update(skip_locked=True)
        receipts = list((await db.execute(stmt)).scalars().all())
        for receipt in receipts:
            entry = await db.get(AuditLog, receipt.audit_log_id)
            if entry is None:
                receipt.status = "FAILED"
                receipt.last_error = "Referenced immutable audit entry not found"
                receipt.attempts += 1
                receipt.next_retry_at = None
                continue
            receipt.status = "RETRYING"
            receipt.attempts += 1
            await db.flush()
            try:
                tx_hash = await adapter.submit(entry)
                if tx_hash:
                    receipt.status = "ANCHORED"
                    receipt.tx_hash = tx_hash
                    receipt.last_error = None
                    receipt.next_retry_at = None
                else:
                    receipt.status = "PENDING"
                    receipt.next_retry_at = datetime.now(timezone.utc) + timedelta(seconds=60)
            except (httpx.HTTPError, ValueError, asyncio.TimeoutError) as exc:
                receipt.last_error = str(exc)[:2000]
                if receipt.attempts >= max_attempts:
                    receipt.status = "FAILED"
                    receipt.next_retry_at = None
                else:
                    receipt.status = "RETRYING"
                    receipt.next_retry_at = datetime.now(timezone.utc) + timedelta(seconds=min(3600, 2 ** receipt.attempts * 5))
            processed += 1
        await db.commit()
    return processed
