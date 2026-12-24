import uuid
from datetime import UTC, datetime

from sqlalchemy import DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class DeploymentIdentity(Base):
    """Single-row table holding the random seed that identifies this deployment.

    The seed lives with the database on purpose: a container can be rebuilt and
    the hostname can change, but a deployment that keeps its database keeps its
    identity. Copying the licence file to another installation brings a
    different seed with it, so the fingerprint no longer matches.
    """

    __tablename__ = "deployment_identity"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    seed: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


def new_seed() -> str:
    return uuid.uuid4().hex
