"""Test configuration.

The backend test-suite runs against a dedicated PostGIS database (separate from
the development database) inside the Compose network. Its URL is derived from
DATABASE_URL by appending ``_test`` to the database name. Tables are created
from the SQLAlchemy metadata (Alembic migrations are exercised separately) and
truncated before every test.
"""

from __future__ import annotations

import os
from collections.abc import Generator
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import pytest
from sqlalchemy import create_engine, text

BASE_DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+psycopg://novi_sad:novi_sad_dev_password@db:5432/novi_sad_business",
)
_parts = urlsplit(BASE_DATABASE_URL)
_base_db_name = _parts.path.lstrip("/") or "novi_sad_business"
TEST_DB_NAME = _base_db_name if _base_db_name.endswith("_test") else f"{_base_db_name}_test"
TEST_DATABASE_URL = urlunsplit(
    (_parts.scheme, _parts.netloc, f"/{TEST_DB_NAME}", _parts.query, _parts.fragment)
)
ADMIN_DATABASE_URL = urlunsplit(
    (_parts.scheme, _parts.netloc, "/postgres", _parts.query, _parts.fragment)
)

# Must happen before any application module reads settings.
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["ENVIRONMENT"] = "test"
os.environ["CELERY_EAGER"] = "true"
os.environ["ENABLE_FIXTURE_SOURCE"] = "true"
os.environ["FIXTURE_SOURCE_FILE"] = str(
    Path(__file__).resolve().parent.parent / "fixtures" / "discovery_fixture.json"
)

# Discovery adapters are always mocked in tests (respx); these endpoints are
# never contacted. Zero backoff/interval keeps retry tests fast.
os.environ["OVERPASS_ENDPOINTS"] = (
    "https://overpass-a.test/api/interpreter,https://overpass-b.test/api/interpreter"
)
os.environ["OVERPASS_TIMEOUT_SECONDS"] = "5"
os.environ["OVERPASS_MAX_RETRIES"] = "2"
os.environ["OVERPASS_RETRY_BACKOFF_SECONDS"] = "0"
os.environ["OVERPASS_MIN_INTERVAL_SECONDS"] = "0"
os.environ["APR_ENABLED"] = "true"
os.environ["APR_ENDPOINT"] = "https://apr.test/api/opendata/companies"
os.environ["APR_TIMEOUT_SECONDS"] = "5"
os.environ["APR_MAX_RETRIES"] = "2"
os.environ["APR_RETRY_BACKOFF_SECONDS"] = "0"
os.environ["APR_MIN_INTERVAL_SECONDS"] = "0"

# Website enrichment is opt-in per test; crawler network access is mocked with
# respx and public DNS resolution is monkeypatched by the tests that need it.
os.environ["DISCOVERY_DEFAULT_ENRICH_WEBSITES"] = "false"
os.environ["DISCOVERY_ENRICHMENT_LIMIT"] = "0"
os.environ["CRAWLER_TIMEOUT_SECONDS"] = "3"
os.environ["CRAWLER_MAX_RETRIES"] = "2"
os.environ["CRAWLER_RETRY_BACKOFF_SECONDS"] = "0"
os.environ["CRAWLER_PER_DOMAIN_DELAY_SECONDS"] = "0"
os.environ["CRAWLER_MAX_CONCURRENCY_PER_DOMAIN"] = "2"

# Geocoder requests are always mocked in tests (respx); rate limiting is
# disabled so tests stay fast.
os.environ["GEOCODER_PROVIDER"] = "nominatim"
os.environ["NOMINATIM_BASE_URL"] = "https://nominatim.test"
os.environ["GEOCODER_RATE_LIMIT_SECONDS"] = "0"
os.environ["GEOCODER_TIMEOUT_SECONDS"] = "3"


def _ensure_test_database() -> None:
    admin_engine = create_engine(ADMIN_DATABASE_URL, isolation_level="AUTOCOMMIT")
    with admin_engine.connect() as connection:
        exists = connection.execute(
            text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": TEST_DB_NAME}
        ).scalar()
        if not exists:
            connection.execute(text(f'CREATE DATABASE "{TEST_DB_NAME}"'))
    admin_engine.dispose()

    test_engine = create_engine(TEST_DATABASE_URL, isolation_level="AUTOCOMMIT")
    with test_engine.connect() as connection:
        connection.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
    test_engine.dispose()


_ensure_test_database()

from app.core.config import get_settings  # noqa: E402

get_settings.cache_clear()

from app.db.seed import seed_sources  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.models import Base  # noqa: E402

assert engine.url.database == TEST_DB_NAME, "Tests must never run against the development database"


@pytest.fixture(scope="session", autouse=True)
def _create_schema() -> Generator[None, None, None]:
    Base.metadata.create_all(bind=engine)
    yield


@pytest.fixture(autouse=True)
def _clean_database(_create_schema) -> Generator[None, None, None]:
    table_names = ", ".join(f'"{table.name}"' for table in Base.metadata.sorted_tables)
    with SessionLocal() as session:
        session.execute(text(f"TRUNCATE TABLE {table_names} RESTART IDENTITY CASCADE"))
        session.commit()
        seed_sources(session)
    yield


@pytest.fixture()
def db_session(_clean_database) -> Generator:
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def client(_clean_database) -> Generator:
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client
