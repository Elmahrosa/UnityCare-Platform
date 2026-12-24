"""Bring a migrated database to parity with the ORM metadata.

The 001 to 004 chain predates the research module and the ICD catalogue, so a
database built with `alembic upgrade head` was missing four tables and a few
indexes that `Base.metadata.create_all()` creates. On Postgres that is not a
cosmetic difference: the research endpoints and the ICD lookups fail at runtime
with "relation does not exist".

This revision adds what is missing and nothing else. It is written to be safe on
a database that was created by create_all() first and migrated afterwards, which
is what the app does today (init_db runs create_all at startup), so every object
is created only when it is absent.

It also tightens the columns the models declare NOT NULL but the earlier
revisions left nullable. Every one of them already carries a server default, so
the backfill is `SET column = DEFAULT`, and the change is a no-op on a database
that has no rows.

Deliberate residue, documented rather than "fixed": the chain stores JSON
columns as JSONB and two surrogate keys as BIGINT where the models declare JSON
and Integer, and it carries three extra indexes (a unique functional index on
the audit chain and two covering indexes). JSONB, BIGINT and the extra
constraints are the better choice on Postgres; reversing them would rewrite live
tables for no benefit.

Revision ID: 005_schema_parity
Revises: 004_deployment_identity
"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "005_schema_parity"
down_revision = "004_deployment_identity"
branch_labels = None
depends_on = None


def _table_exists(name):
    return name in sa.inspect(op.get_bind()).get_table_names()


def _index_exists(index_name):
    return op.get_bind().execute(
        sa.text("SELECT 1 FROM pg_indexes WHERE schemaname = current_schema() AND indexname = :name"),
        {"name": index_name},
    ).first() is not None


def _enum_exists(name):
    return op.get_bind().execute(
        sa.text(
            "SELECT 1 FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace "
            "WHERE t.typtype = 'e' AND t.typname = :name AND n.nspname = current_schema()"
        ),
        {"name": name},
    ).first() is not None


def _create_enum(name, labels):
    if _enum_exists(name):
        return
    values = ", ".join("'" + label + "'" for label in labels)
    op.execute("CREATE TYPE " + name + " AS ENUM (" + values + ")")


def _is_nullable(table, column):
    row = op.get_bind().execute(
        sa.text(
            "SELECT is_nullable FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = :t AND column_name = :c"
        ),
        {"t": table, "c": column},
    ).first()
    return bool(row) and row[0] == "YES"


def _create_index_if_absent(index_name, table, columns, unique=False):
    if _index_exists(index_name):
        return
    op.create_index(index_name, table, columns, unique=unique)


# Columns the models declare NOT NULL that 001 to 004 created as nullable.
# Each already has a server default, so DEFAULT is a safe backfill.
_NOT_NULL = {
    "audit_events": ["timestamp"],
    "consent_versions": ["changed_at"],
    "consents": ["jurisdiction", "version", "created_at", "updated_at"],
    "patients": ["version_id", "is_active", "created_at", "updated_at"],
    "roles": ["permissions"],
    "sessions": ["is_active", "created_at"],
    "users": ["mfa_enabled", "is_active", "locale", "failed_login_attempts", "created_at", "updated_at"],
}


def upgrade():
    # The research module declares five enums. SQLAlchemy stores the member
    # name, so the labels are upper case.
    _create_enum("irbstatus", ["APPROVED", "PENDING", "EXPIRED", "REJECTED", "NOT_REQUIRED"])
    _create_enum("dataclassification", ["PUBLIC", "INTERNAL", "CONFIDENTIAL", "PHI", "RESTRICTED"])
    _create_enum("cohorttype", ["OPEN", "BLINDED", "CONTROLLED"])
    _create_enum("accesspurpose", ["RESEARCH", "QUALITY_ASSURANCE", "AUDIT", "REPRODUCTION", "COLLABORATION"])
    _create_enum("complianceverdict", ["GRANTED", "DENIED", "PENDING_REVIEW"])

    if not _table_exists("icd_codes"):
        op.create_table(
            "icd_codes",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("code", sa.String(20), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("category", sa.String(100)),
            sa.Column("is_active", sa.Boolean(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_icd_codes_code", "icd_codes", ["code"], unique=True)

    if not _table_exists("research_studies"):
        op.create_table(
            "research_studies",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("name", sa.String(255), nullable=False),
            sa.Column("description", sa.Text()),
            sa.Column("irb_status", postgresql.ENUM(name="irbstatus", create_type=False), nullable=False),
            sa.Column("irb_approval_date", sa.DateTime(timezone=True)),
            sa.Column("irb_expiry_date", sa.DateTime(timezone=True)),
            sa.Column(
                "data_classification",
                postgresql.ENUM(name="dataclassification", create_type=False),
                nullable=False,
            ),
            sa.Column("geographic_scope", sa.String(50)),
            sa.Column("principal_investigator", sa.String(255), nullable=False),
            sa.Column("institution", sa.String(255), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_research_studies_irb_status", "research_studies", ["irb_status"])

    if not _table_exists("research_cohorts"):
        op.create_table(
            "research_cohorts",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column(
                "study_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("research_studies.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("name", sa.String(255), nullable=False),
            sa.Column("cohort_type", postgresql.ENUM(name="cohorttype", create_type=False), nullable=False),
            sa.Column("description", sa.Text()),
            sa.Column("member_count", sa.Integer(), nullable=False),
            sa.Column("allowed_purposes", sa.JSON(), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_research_cohorts_study_id", "research_cohorts", ["study_id"])

    if not _table_exists("research_access_logs"):
        op.create_table(
            "research_access_logs",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column(
                "study_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("research_studies.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "cohort_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("research_cohorts.id", ondelete="SET NULL"),
            ),
            sa.Column(
                "requester_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("purpose", postgresql.ENUM(name="accesspurpose", create_type=False), nullable=False),
            sa.Column("verdict", postgresql.ENUM(name="complianceverdict", create_type=False), nullable=False),
            sa.Column("explanation", sa.Text()),
            sa.Column("dimensions_evaluated", sa.JSON(), nullable=False),
            sa.Column("access_time", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_research_access_logs_study_id", "research_access_logs", ["study_id"])
        op.create_index("ix_research_access_logs_requester_id", "research_access_logs", ["requester_id"])

    for table, columns in _NOT_NULL.items():
        if not _table_exists(table):
            continue
        for column in columns:
            if not _is_nullable(table, column):
                continue
            op.execute("UPDATE " + table + " SET " + column + " = DEFAULT WHERE " + column + " IS NULL")
            op.execute("ALTER TABLE " + table + " ALTER COLUMN " + column + " SET NOT NULL")

    # Indexes the models declare that the earlier revisions never created.
    if _table_exists("patients"):
        _create_index_if_absent("ix_patients_user_id", "patients", ["user_id"])
    if _table_exists("audit_logs"):
        _create_index_if_absent("ix_audit_logs_hospital_id", "audit_logs", ["hospital_id"])
    if _table_exists("telemedicine_signals"):
        _create_index_if_absent("ix_telemedicine_signals_room_id", "telemedicine_signals", ["room_id"])
    if _table_exists("teos_anchor_receipts"):
        _create_index_if_absent(
            "ix_teos_anchor_receipts_next_retry_at", "teos_anchor_receipts", ["next_retry_at"]
        )


def downgrade():
    for table, columns in _NOT_NULL.items():
        if not _table_exists(table):
            continue
        for column in columns:
            if _is_nullable(table, column):
                continue
            op.execute("ALTER TABLE " + table + " ALTER COLUMN " + column + " DROP NOT NULL")

    for index_name, table in (
        ("ix_teos_anchor_receipts_next_retry_at", "teos_anchor_receipts"),
        ("ix_telemedicine_signals_room_id", "telemedicine_signals"),
        ("ix_audit_logs_hospital_id", "audit_logs"),
        ("ix_patients_user_id", "patients"),
    ):
        if _table_exists(table) and _index_exists(index_name):
            op.drop_index(index_name, table_name=table)

    for table in ("research_access_logs", "research_cohorts", "research_studies", "icd_codes"):
        if _table_exists(table):
            op.drop_table(table)

    # Enum types belong to this revision; PostgreSQL refuses to drop a type that
    # is still referenced, so only drop the ones nothing depends on any more.
    for name in ("complianceverdict", "accesspurpose", "cohorttype", "dataclassification", "irbstatus"):
        op.execute("DROP TYPE IF EXISTS " + name)
