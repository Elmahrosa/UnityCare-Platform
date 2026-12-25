"""Link a consent to a patient profile even when that patient has no login.

Patient consent still requires a ``patient_id`` referencing ``users.id`` (NOT NULL,
ON DELETE CASCADE). ``patient_profile_id`` is an optional, additional link to a
``patients`` row, which may exist without a ``user_id``. Deleting the profile sets
the link to NULL instead of deleting the consent and its audit history.

Revision ID: 006_consent_patient_profile
Revises: 005_schema_parity
"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "006_consent_patient_profile"
down_revision = "005_schema_parity"
branch_labels = None
depends_on = None

FK_NAME = "fk_consents_patient_profile_id_patients"
INDEX_NAME = "ix_consents_patient_profile_id"


def _column_exists(table: str, column: str) -> bool:
    return any(c["name"] == column for c in sa.inspect(op.get_bind()).get_columns(table))


def _constraint_exists(table: str, name: str) -> bool:
    insp = sa.inspect(op.get_bind())
    return any(fk["name"] == name for fk in insp.get_foreign_keys(table))


def _index_exists(table: str, name: str) -> bool:
    return any(ix["name"] == name for ix in sa.inspect(op.get_bind()).get_indexes(table))


def upgrade():
    if not _column_exists("consents", "patient_profile_id"):
        op.add_column(
            "consents",
            sa.Column("patient_profile_id", postgresql.UUID(as_uuid=True), nullable=True),
        )
    if not _constraint_exists("consents", FK_NAME):
        op.create_foreign_key(
            FK_NAME,
            "consents",
            "patients",
            ["patient_profile_id"],
            ["id"],
            ondelete="SET NULL",
        )
    if not _index_exists("consents", INDEX_NAME):
        op.create_index(INDEX_NAME, "consents", ["patient_profile_id"])


def downgrade():
    if _index_exists("consents", INDEX_NAME):
        op.drop_index(INDEX_NAME, table_name="consents")
    if _constraint_exists("consents", FK_NAME):
        op.drop_constraint(FK_NAME, "consents", type_="foreignkey")
    if _column_exists("consents", "patient_profile_id"):
        op.drop_column("consents", "patient_profile_id")
