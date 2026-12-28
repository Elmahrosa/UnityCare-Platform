"""Encrypt TOTP secrets at rest and add MFA challenge / recovery-code tables.

Existing plaintext ``users.mfa_secret`` values are encrypted in place using the
key from MFA_ENCRYPTION_KEY (or ENCRYPTION_KEY), which is supplied via the
environment and never committed. Downgrade decrypts those rows back.

Revision ID: 007_mfa_session_hardening
Revises: 006_consent_patient_profile
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op
from app.utils.mfa_crypto import CIPHER_PREFIX, decrypt_mfa_secret, encrypt_mfa_secret

revision = "007_mfa_session_hardening"
down_revision = "006_consent_patient_profile"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)


def _uuid_column():
    # PostgreSQL is the only supported production backend; SQLite is used for
    # unit tests via Base.metadata.create_all, not via Alembic.
    return UUID


def upgrade():
    op.create_table(
        "mfa_recovery_codes",
        sa.Column("id", _uuid_column(), primary_key=True),
        sa.Column("user_id", _uuid_column(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code_hash", sa.String(255), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_mfa_recovery_codes_user_id", "mfa_recovery_codes", ["user_id"])
    op.create_table(
        "mfa_challenges",
        sa.Column("id", _uuid_column(), primary_key=True),
        sa.Column("user_id", _uuid_column(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_mfa_challenges_user_id", "mfa_challenges", ["user_id"])

    bind = op.get_bind()
    id_type = sa.String(36) if bind.dialect.name == "sqlite" else UUID
    users = sa.table("users", sa.column("id", id_type), sa.column("mfa_secret", sa.String(255)))
    rows = bind.execute(sa.select(users.c.id, users.c.mfa_secret).where(users.c.mfa_secret.is_not(None))).all()
    for user_id, secret in rows:
        if secret and not secret.startswith(CIPHER_PREFIX):
            encrypted = encrypt_mfa_secret(secret)
            bind.execute(users.update().where(users.c.id == user_id).values(mfa_secret=encrypted))


def downgrade():
    bind = op.get_bind()
    id_type = sa.String(36) if bind.dialect.name == "sqlite" else UUID
    users = sa.table("users", sa.column("id", id_type), sa.column("mfa_secret", sa.String(255)))
    rows = bind.execute(sa.select(users.c.id, users.c.mfa_secret).where(users.c.mfa_secret.is_not(None))).all()
    for user_id, secret in rows:
        if secret and secret.startswith(CIPHER_PREFIX):
            bind.execute(users.update().where(users.c.id == user_id).values(mfa_secret=decrypt_mfa_secret(secret)))

    op.drop_index("ix_mfa_challenges_user_id", table_name="mfa_challenges")
    op.drop_table("mfa_challenges")
    op.drop_index("ix_mfa_recovery_codes_user_id", table_name="mfa_recovery_codes")
    op.drop_table("mfa_recovery_codes")
