"""Integrate hospital tenancy and telemedicine schema.

Revision ID: 002_hospital_integrity
Revises: 001
"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "002_hospital_integrity"
down_revision = "001"
branch_labels = None
depends_on = None


def _table_exists(name):
    return name in sa.inspect(op.get_bind()).get_table_names()


def _column_exists(table, column):
    return _table_exists(table) and column in {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def _enum_exists(name):
    """True when an enum type with this name exists in the current schema.

    SQLAlchemy 2 dropped the one-argument form of PGDialect.has_type(): the
    dialect method now needs the connection and the type name, and the public
    reflection API (Inspector) has no type lookup at all. Asking the PostgreSQL
    catalog is exact on every supported version and does not depend on a
    private dialect signature.
    """
    bind = op.get_bind()
    return bind.execute(
        sa.text(
            "SELECT 1 FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace "
            "WHERE t.typtype = 'e' AND t.typname = :name AND n.nspname = current_schema()"
        ),
        {"name": name},
    ).first() is not None


def upgrade():
    op.create_table(
        "hospitals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        if_not_exists=True,
    )

    # PostgreSQL enum labels are additive. Keep old labels for rollback/application
    # compatibility; row data is normalized to the new lifecycle values below.
    for value in ("doctor", "nurse", "pharmacist", "lab_tech", "hospital_admin", "super_admin"):
        op.execute(sa.text(f"ALTER TYPE userrole ADD VALUE IF NOT EXISTS '{value}'"))
    if _enum_exists("appointmentstatus"):
        for value in ("scheduled", "checked_in", "in_consultation", "no_show"):
            op.execute(sa.text(f"ALTER TYPE appointmentstatus ADD VALUE IF NOT EXISTS '{value}'"))
    else:
        op.execute("CREATE TYPE appointmentstatus AS ENUM ('scheduled','checked_in','in_consultation','completed','no_show','cancelled')")

    for table in ("users", "patients", "vitals", "appointments", "medical_records"):
        if _table_exists(table) and not _column_exists(table, "hospital_id"):
            op.add_column(table, sa.Column("hospital_id", postgresql.UUID(as_uuid=True), nullable=True))
            op.create_foreign_key(f"fk_{table}_hospital_id_hospitals", table, "hospitals", ["hospital_id"], ["id"], ondelete="RESTRICT")
            op.create_index(f"ix_{table}_hospital_id", table, ["hospital_id"])

    # Older installs may have relied on create_all() for the clinical tables;
    # create the tables if absent so upgrading from either installation path works.
    if not _table_exists("vitals"):
        op.create_table("vitals",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("hospital_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("hospitals.id", ondelete="RESTRICT")),
            sa.Column("heart_rate", sa.Integer()), sa.Column("oxygen_saturation", sa.Float()),
            sa.Column("blood_pressure_systolic", sa.Integer()), sa.Column("blood_pressure_diastolic", sa.Integer()),
            sa.Column("temperature", sa.Float()), sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()))
        op.create_index("ix_vitals_user_id", "vitals", ["user_id"])
        op.create_index("ix_vitals_hospital_id", "vitals", ["hospital_id"])
    if not _table_exists("appointments"):
        op.create_table("appointments",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("patient_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("doctor_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("hospital_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("hospitals.id", ondelete="RESTRICT")),
            sa.Column("status", postgresql.ENUM(name="appointmentstatus", create_type=False), nullable=False, server_default="scheduled"),
            sa.Column("reason", sa.Text()), sa.Column("notes", sa.Text()),
            sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=False), sa.Column("duration_minutes", sa.Integer(), nullable=False, server_default="30"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()))
        op.create_index("ix_appointments_patient_id", "appointments", ["patient_id"])
        op.create_index("ix_appointments_doctor_id", "appointments", ["doctor_id"])
        op.create_index("ix_appointments_hospital_id", "appointments", ["hospital_id"])
        op.create_index("ix_appointments_doctor_slot", "appointments", ["doctor_id", "scheduled_at"])
    if not _table_exists("medical_records"):
        op.create_table("medical_records",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("patient_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("doctor_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")),
            sa.Column("hospital_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("hospitals.id", ondelete="RESTRICT")),
            sa.Column("record_type", sa.String(50), nullable=False), sa.Column("title", sa.String(255), nullable=False),
            sa.Column("description", sa.Text()), sa.Column("icd_code", sa.String(20)), sa.Column("icd_description", sa.Text()),
            sa.Column("data", postgresql.JSONB()), sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()))
        op.create_index("ix_medical_records_patient_id", "medical_records", ["patient_id"])
        op.create_index("ix_medical_records_hospital_id", "medical_records", ["hospital_id"])
        op.create_index("ix_medical_records_icd_code", "medical_records", ["icd_code"])
    if _table_exists("appointments"):
        op.execute("UPDATE appointments SET status='scheduled' WHERE status::text='pending'")
        op.execute("UPDATE appointments SET status='in_consultation' WHERE status::text='in_progress'")
    if not _table_exists("telemedicine_sessions"):
        op.create_table("telemedicine_sessions",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("hospital_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("hospitals.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("appointment_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("appointments.id", ondelete="CASCADE"), nullable=False, unique=True),
            sa.Column("room_id", sa.String(64), nullable=False, unique=True),
            sa.Column("started_at", sa.DateTime(timezone=True)), sa.Column("ended_at", sa.DateTime(timezone=True)),
            sa.Column("clinical_note_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("medical_records.id", ondelete="SET NULL")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()))
        op.create_index("ix_telemedicine_sessions_hospital_id", "telemedicine_sessions", ["hospital_id"])
    if not _table_exists("medical_record_versions"):
        op.create_table("medical_record_versions",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("record_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("medical_records.id", ondelete="CASCADE"), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False), sa.Column("snapshot", postgresql.JSONB(), nullable=False),
            sa.Column("changed_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")),
            sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint("record_id", "version", name="uq_medical_record_version"))
        op.create_index("ix_medical_record_versions_record_id", "medical_record_versions", ["record_id"])
    if not _table_exists("telemedicine_signals"):
        op.create_table("telemedicine_signals",
            sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column("room_id", sa.String(64), sa.ForeignKey("telemedicine_sessions.room_id", ondelete="CASCADE"), nullable=False),
            sa.Column("sender_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("kind", sa.String(20), nullable=False), sa.Column("payload", postgresql.JSONB(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()))
        op.create_index("ix_telemedicine_signals_room_id_id", "telemedicine_signals", ["room_id", "id"])


def downgrade():
    # PostgreSQL enum labels cannot safely be removed while values may exist. Keep
    # the added labels; downgrade removes the dependent schema, not enum values.
    # Tables this revision creates (and the ones it may have inherited from an
    # older create_all install) are dropped here, children first, because 001
    # drops users and patients and cannot do that while a foreign key still
    # points at them.
    for table in (
        "telemedicine_signals",
        "medical_record_versions",
        "telemedicine_sessions",
        "medical_records",
        "appointments",
        "vitals",
    ):
        if _table_exists(table):
            op.drop_table(table)
    for table in ("patients", "users"):
        if _column_exists(table, "hospital_id"):
            op.drop_index(f"ix_{table}_hospital_id", table_name=table)
            # Tables created inside this revision got an inline, auto-named
            # foreign key; older installs got the explicit name above. Ask the
            # database which name it actually used instead of guessing.
            for fk in sa.inspect(op.get_bind()).get_foreign_keys(table):
                if fk.get("constrained_columns") == ["hospital_id"] and fk.get("name"):
                    op.drop_constraint(fk["name"], table, type_="foreignkey")
                    break
            op.drop_column(table, "hospital_id")
    if _table_exists("hospitals"):
        op.drop_table("hospitals")
