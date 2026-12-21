"""Test configuration.

Integration tests use a real PostgreSQL database (never mocks for transactions/idempotency):
* schema is migrated with Alembic as the OWNER role (so migrations are tested too);
* the API connects as the non-owner APP role, so Row-Level Security is exercised.

Defaults match `docker compose up -d postgres`. Override with MERCANT_TEST_DATABASE_URL and
MERCANT_TEST_MIGRATIONS_DATABASE_URL (CI uses a Postgres service container).
"""

from __future__ import annotations

import os

os.environ.update(
    {
        "MERCANT_ENVIRONMENT": "test",
        "MERCANT_DATABASE_URL": os.environ.get(
            "MERCANT_TEST_DATABASE_URL",
            "postgresql+psycopg://mercant_app:mercant_app@localhost:5432/mercant_test",
        ),
        "MERCANT_MIGRATIONS_DATABASE_URL": os.environ.get(
            "MERCANT_TEST_MIGRATIONS_DATABASE_URL",
            "postgresql+psycopg://mercant_owner:mercant_owner@localhost:5432/mercant_test",
        ),
        "MERCANT_AUTH_PROVIDER": "mock",
        "MERCANT_STORAGE_BACKEND": "memory",
        "MERCANT_QUEUE_BACKEND": "memory",
        "MERCANT_EVENTS_BACKEND": "memory",
        "MERCANT_EMAIL_BACKEND": "memory",
        "MERCANT_LOG_FORMAT": "console",
        "MERCANT_LOG_LEVEL": "WARNING",
        "MERCANT_AWS_ENDPOINT_URL": "",
    }
)

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.queue import InMemoryQueue, get_queue
from app.core.storage import InMemoryStorage, get_storage
from app.events.publisher import InMemoryPublisher, get_publisher

PRESERVED_TABLES = {"alembic_version", "plans"}


@pytest.fixture(scope="session")
def migrated_db() -> str:
    settings = get_settings()
    owner_url = settings.migrations_database_url
    assert owner_url
    cfg = Config("alembic.ini")
    cfg.attributes["url"] = owner_url
    try:
        engine = create_engine(owner_url)
        with engine.begin() as conn:  # start from an empty schema every session
            conn.execute(text("DROP SCHEMA public CASCADE"))
            conn.execute(text("CREATE SCHEMA public"))
        engine.dispose()
        # Migration round trip: every upgrade must be reversible on an empty database.
        command.upgrade(cfg, "head")
        command.downgrade(cfg, "base")
        command.upgrade(cfg, "head")
    except Exception as exc:  # pragma: no cover - environment problem, not a test failure
        pytest.exit(f"Cannot migrate the test database ({exc}). Is Postgres running?", 2)
    return owner_url


@pytest.fixture(autouse=True)
def _clean_state(request: pytest.FixtureRequest) -> None:
    if "integration" in request.keywords:
        owner_url = request.getfixturevalue("migrated_db")
        engine = create_engine(owner_url)
        with engine.begin() as conn:
            tables = conn.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            ).scalars()
            names = [t for t in tables if t not in PRESERVED_TABLES]
            conn.execute(text(f"TRUNCATE {', '.join(names)} RESTART IDENTITY CASCADE"))
        engine.dispose()
    storage, queue, publisher = get_storage(), get_queue(), get_publisher()
    assert isinstance(storage, InMemoryStorage)
    assert isinstance(queue, InMemoryQueue)
    assert isinstance(publisher, InMemoryPublisher)
    storage.objects.clear()
    queue.messages.clear()
    publisher.events.clear()


@pytest.fixture(scope="session")
def client() -> Iterator[TestClient]:
    from app.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture
def storage() -> InMemoryStorage:
    s = get_storage()
    assert isinstance(s, InMemoryStorage)
    return s


@pytest.fixture
def queue() -> InMemoryQueue:
    q = get_queue()
    assert isinstance(q, InMemoryQueue)
    return q


@pytest.fixture
def publisher() -> InMemoryPublisher:
    p = get_publisher()
    assert isinstance(p, InMemoryPublisher)
    return p


Headers = dict[str, str]


@pytest.fixture
def login(client: TestClient) -> Callable[[str], Headers]:
    def _login(email: str) -> Headers:
        response = client.post("/api/v1/dev/token", json={"email": email})
        assert response.status_code == 200, response.text
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    return _login


@pytest.fixture
def onboard(client: TestClient, login: Callable[[str], Headers]) -> Callable[..., Headers]:
    def _onboard(email: str, business: str = "Test Shop", **extra: Any) -> Headers:
        headers = login(email)
        body = {"business_name": business, "owner_name": "Owner", **extra}
        response = client.post("/api/v1/onboarding", json=body, headers=headers)
        assert response.status_code == 201, response.text
        return headers

    return _onboard


@pytest.fixture
def make_product(client: TestClient) -> Callable[..., dict[str, Any]]:
    def _make(headers: Headers, **overrides: Any) -> dict[str, Any]:
        body = {"name": "Widget", "price_minor": 10_000, "initial_stock": 10, **overrides}
        response = client.post("/api/v1/catalog/products", json=body, headers=headers)
        assert response.status_code == 201, response.text
        return dict(response.json())

    return _make
