import os

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import NullPool

from app.config import settings


def _async_database_url() -> str:
    url = settings.database_url
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
    return url


def _engine_options() -> dict:
    if "postgresql" not in settings.database_url:
        return {}

    if os.getenv("VERCEL"):
        # Serverless instances are numerous, short-lived and frozen between
        # requests. A local pool on top of Supabase's pooler multiplies
        # connections and exhausts the database, so let the pooler pool.
        # Prepared statements live on the connection, which NullPool discards
        # after every checkout, so caching them buys nothing here and breaks
        # with transaction-mode poolers.
        return {
            "poolclass": NullPool,
            "connect_args": {"statement_cache_size": 0},
        }

    return {"pool_size": settings.db_pool_size, "max_overflow": settings.db_max_overflow}


engine = create_async_engine(
    _async_database_url(),
    echo=settings.debug,
    **_engine_options(),
)
async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


async def get_db():
    async with async_session() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
