"""Dialect-portable column types shared by ORM models.

PostgreSQL stores JSON columns as JSONB and autoincrementing surrogate keys as
BIGINT; SQLite (used by the test suite) needs plain JSON and INTEGER PRIMARY KEY
for autoincrement. Keeping these in one place keeps Alembic autogenerate clean on
both dialects without conditional logic in every model.
"""
from sqlalchemy import JSON, BigInteger, Integer
from sqlalchemy.dialects.postgresql import JSONB

PORTABLE_JSON = JSON().with_variant(JSONB(), "postgresql")
BIGINT_PK = BigInteger().with_variant(Integer, "sqlite")
