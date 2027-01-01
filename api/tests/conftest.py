import asyncio
import logging
import os
import warnings

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from testcontainers.postgres import PostgresContainer

# Pin a test-only signing key before app settings load, overriding any short
# dev key from .env (PyJWT warns on HMAC keys under 32 bytes).
os.environ["SECRET_KEY"] = "test-secret-key-for-pytest-only-not-for-production"

from app.database import Base, get_db

# Suppress SQLAlchemy pool connection errors during test cleanup
logging.getLogger("sqlalchemy.pool.impl.AsyncAdaptedQueuePool").setLevel(
    logging.CRITICAL
)

# Filter out the specific async warning that occurs during testing
# This is a known issue with async SQLAlchemy connections in tests
warnings.filterwarnings(
    "ignore",
    message="coroutine.*was never awaited",
    category=RuntimeWarning,
    module=".*",
)

# Filter out connection cleanup warnings during test teardown
warnings.filterwarnings(
    "ignore",
    message=".*Event loop is closed.*",
    category=RuntimeWarning,
    module=".*",
)

# Filter out SQLAlchemy pool cleanup errors during testing
warnings.filterwarnings(
    "ignore",
    message=".*Exception terminating connection.*",
    category=Warning,
    module=".*",
)

# Suppress asyncpg connection closure warnings
warnings.filterwarnings("ignore", category=DeprecationWarning, module="asyncpg.*")


@pytest.fixture(scope="session")
def postgres_container():
    """Start PostgreSQL container for tests."""
    with PostgresContainer("postgres:16") as postgres:
        yield postgres


@pytest.fixture
async def test_engine(postgres_container):
    """Create engine for each test to avoid event loop issues."""
    db_url = postgres_container.get_connection_url().replace("psycopg2", "asyncpg")
    engine = create_async_engine(
        db_url,
        echo=False,
        pool_pre_ping=False,  # Disable pre-ping to avoid cleanup issues
        pool_recycle=300,
        pool_timeout=10,
        pool_size=2,  # Smaller pool for tests
        max_overflow=5,
        connect_args={"server_settings": {"application_name": "pytest"}},
    )

    # Create tables
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    yield engine

    # Clear rows between tests so state never leaks across the session-scoped DB.
    async with engine.begin() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            await conn.execute(table.delete())

    # Graceful engine disposal with error handling
    try:
        # Use a shorter timeout and handle cleanup gracefully
        await asyncio.wait_for(engine.dispose(), timeout=2.0)
    except TimeoutError:
        # If disposal times out, the connections will be forcefully closed
        pass
    except Exception:
        # Ignore other disposal errors during test cleanup
        logging.getLogger(__name__).debug("Engine disposal failed", exc_info=True)


@pytest.fixture
def session_factory(test_engine):
    """Session factory for tests that need direct database access."""
    return async_sessionmaker(test_engine, expire_on_commit=False)


@pytest.fixture
async def async_client(test_engine, session_factory):
    """Create async test client with test database."""

    async def get_test_db():
        async with session_factory() as session:
            yield session

    # Override the database dependency on root and mounted sub-apps
    # (mounted FastAPI sub-apps do not inherit parent dependency_overrides).
    from app.main import app as fastapi_app
    from app.main import app_api, internal_api

    for sub_app in (fastapi_app, app_api, internal_api):
        sub_app.dependency_overrides[get_db] = get_test_db

    # Also override the database engine at the module level to prevent conflicts
    import app.database

    original_engine = app.database.async_engine
    original_session_local = app.database.AsyncSessionLocal

    app.database.async_engine = test_engine
    app.database.AsyncSessionLocal = session_factory

    async with AsyncClient(
        transport=ASGITransport(app=fastapi_app), base_url="http://localhost"
    ) as ac:
        yield ac

    # Cleanup - ensure proper order and error handling
    for sub_app in (fastapi_app, app_api, internal_api):
        sub_app.dependency_overrides.clear()

    # Restore original database setup
    app.database.async_engine = original_engine
    app.database.AsyncSessionLocal = original_session_local
