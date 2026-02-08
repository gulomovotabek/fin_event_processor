import uuid
from collections.abc import AsyncGenerator

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.security import hash_password
from app.db.session import get_async_db
from app.main import create_app
from app.models import Base
from app.models.user import User

# Use test-postgres on port 5433
TEST_DB_URL = "postgresql+asyncpg://postgres:postgres@localhost:5433/eventprocessor"

# Tables to truncate between tests (order matters for FK constraints)
_TABLES = ["processing_attempts", "events", "users"]


@pytest_asyncio.fixture
async def db_engine():
    """Create a fresh engine per test to avoid cross-event-loop connection pool issues."""
    engine = create_async_engine(TEST_DB_URL, echo=False, pool_size=5)
    # Ensure tables exist
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def db_session(db_engine) -> AsyncGenerator[AsyncSession, None]:
    """Each test gets its own session. Tables are truncated after."""
    session_factory = async_sessionmaker(
        bind=db_engine, class_=AsyncSession, expire_on_commit=False
    )
    async with session_factory() as session:
        yield session
    # Clean up all data after each test
    async with db_engine.begin() as conn:
        for table in _TABLES:
            await conn.execute(text(f"TRUNCATE TABLE {table} CASCADE"))


@pytest_asyncio.fixture
async def client(db_engine, db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    app = create_app()

    # Override the DB dependency to use a session bound to the test engine.
    # Important: we create a new session from the same engine so that
    # the app's own commit/rollback works normally, and data written
    # through the app is visible via db_session (same engine/connection pool).
    test_session_factory = async_sessionmaker(
        bind=db_engine, class_=AsyncSession, expire_on_commit=False
    )

    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        async with test_session_factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_async_db] = override_get_db

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as c:
        yield c


async def _create_user(
    db_session: AsyncSession, *, email: str, password: str, role: str = "user"
) -> User:
    user = User(
        id=uuid.uuid4(),
        email=email,
        password_hash=hash_password(password),
        role=role,
        is_active=True,
    )
    db_session.add(user)
    await db_session.commit()
    return user


@pytest_asyncio.fixture
async def test_user(db_session: AsyncSession) -> User:
    return await _create_user(db_session, email="test@example.com", password="TestPass123!")


@pytest_asyncio.fixture
async def admin_user(db_session: AsyncSession) -> User:
    return await _create_user(
        db_session, email="admin@example.com", password="AdminPass123!", role="admin"
    )


@pytest_asyncio.fixture
async def auth_headers(client: AsyncClient, test_user: User) -> dict[str, str]:
    response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "TestPass123!"},
    )
    token = response.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest_asyncio.fixture
async def admin_headers(client: AsyncClient, admin_user: User) -> dict[str, str]:
    response = await client.post(
        "/api/v1/auth/login",
        data={"username": admin_user.email, "password": "AdminPass123!"},
    )
    token = response.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}
