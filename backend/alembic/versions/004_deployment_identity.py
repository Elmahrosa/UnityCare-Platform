"""Deployment identity seed used by offline licence fingerprints.

Revision ID: 004_deployment_identity
Revises: 003_teos_audit_trail
"""
import sqlalchemy as sa

from alembic import op

revision = "004_deployment_identity"
down_revision = "003_teos_audit_trail"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "deployment_identity",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("seed", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("id = 1", name="ck_deployment_identity_single_row"),
    )


def downgrade():
    op.drop_table("deployment_identity")
