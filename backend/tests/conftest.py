"""
Shared pytest fixtures.

Uses SQLite in-memory (via aiosqlite) so tests run with no external services.
pgvector is not available in SQLite — vector columns are skipped in test models.
"""
import os
import pytest_asyncio
import pytest

# Point at an in-memory SQLite DB before anything imports settings
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("OPENAI_API_KEY", "sk-test")
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-for-tests-only")

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.db.database import Base
# Import models so metadata is populated
import app.db.models  # noqa: F401


TEST_DB_URL = "sqlite+aiosqlite:///:memory:"


@pytest.fixture(scope="session")
def engine():
    return create_async_engine(
        TEST_DB_URL,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )


@pytest_asyncio.fixture(scope="session")
async def tables(engine):
    async with engine.begin() as conn:
        # SQLite doesn't support pgvector — patch Vector columns to plain Text
        from sqlalchemy import Text
        for table in Base.metadata.tables.values():
            for col in table.columns:
                if hasattr(col.type, "__visit_name__") and col.type.__visit_name__ == "VECTOR":
                    col.type = Text()
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest_asyncio.fixture
async def db(engine, tables):
    async_session = async_sessionmaker(engine, expire_on_commit=False)
    async with async_session() as session:
        yield session
        await session.rollback()
