"""Append-only SHA-256 audit ledger and mutable TEOS delivery receipts.

Revision ID: 003_teos_audit_trail
Revises: 002_hospital_integrity
"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "003_teos_audit_trail"
down_revision = "002_hospital_integrity"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "audit_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("sequence_num", sa.BigInteger(), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("hospital_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("hospitals.id", ondelete="RESTRICT")),
        sa.Column("actor_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("actor_role", sa.String(50), nullable=False),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("resource_type", sa.String(100), nullable=False),
        sa.Column("resource_id", sa.String(255)),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("rule_path", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("model_version", sa.String(100)),
        sa.Column("human_readable_rationale", sa.Text(), nullable=False),
        sa.Column("prev_hash", sa.String(64)),
        sa.Column("entry_hash", sa.String(64), nullable=False),
        sa.CheckConstraint("sequence_num > 0", name="ck_audit_logs_sequence_positive"),
    )
    # COALESCE makes the global/null-hospital chain unique as well.
    op.create_index(
        "uq_audit_logs_hospital_sequence",
        "audit_logs",
        [sa.text("COALESCE(hospital_id, '00000000-0000-0000-0000-000000000000'::uuid)"), "sequence_num"],
        unique=True,
    )
    op.create_index("ix_audit_logs_timestamp", "audit_logs", ["timestamp"])
    op.create_index("ix_audit_logs_actor_id", "audit_logs", ["actor_id"])
    op.create_index("ix_audit_logs_resource", "audit_logs", ["resource_type", "resource_id"])

    op.create_table(
        "teos_anchor_receipts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("audit_log_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("audit_logs.id", ondelete="RESTRICT"), nullable=False, unique=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="PENDING"),
        sa.Column("tx_hash", sa.String(255)),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_retry_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.Text()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('PENDING','ANCHORED','FAILED','RETRYING')", name="ck_teos_receipt_status"),
        sa.CheckConstraint("attempts >= 0", name="ck_teos_receipt_attempts"),
    )
    op.create_index("ix_teos_receipts_due", "teos_anchor_receipts", ["status", "next_retry_at"])
    op.execute("""
        CREATE FUNCTION reject_audit_log_mutation() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'audit_logs is append-only; UPDATE and DELETE are forbidden'
                USING ERRCODE = '55000';
        END;
        $$ LANGUAGE plpgsql
    """)
    op.execute("""
        CREATE TRIGGER audit_logs_no_update_delete
        BEFORE UPDATE OR DELETE ON audit_logs
        FOR EACH ROW EXECUTE FUNCTION reject_audit_log_mutation()
    """)


def downgrade():
    op.execute("DROP TRIGGER IF EXISTS audit_logs_no_update_delete ON audit_logs")
    op.execute("DROP FUNCTION IF EXISTS reject_audit_log_mutation()")
    op.drop_table("teos_anchor_receipts")
    op.drop_table("audit_logs")
