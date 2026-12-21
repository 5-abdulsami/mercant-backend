"""Tenant A must not read, update, delete, export or infer Tenant B's data."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.queue import InMemoryQueue
from app.core.storage import InMemoryStorage
from workers.import_export_worker.handler import handle_message

pytestmark = pytest.mark.integration


@pytest.fixture
def two_tenants(
    onboard: Callable[..., dict[str, str]], make_product: Callable[..., dict[str, Any]]
) -> tuple[dict[str, str], dict[str, str], dict[str, Any]]:
    a = onboard("a@example.com", "Shop A")
    b = onboard("b@example.com", "Shop B")
    b_product = make_product(b, name="B secret product", sku="B-SKU", barcode="B-BAR")
    return a, b, b_product


def test_cannot_read_other_tenants_product(client: TestClient, two_tenants: Any) -> None:
    a, _, b_product = two_tenants
    assert client.get(f"/api/v1/catalog/products/{b_product['id']}", headers=a).status_code == 404
    assert client.get("/api/v1/catalog/products", headers=a).json()["items"] == []
    search = client.get("/api/v1/catalog/products/search", params={"q": "secret"}, headers=a)
    assert search.json() == []
    lookup = client.get("/api/v1/catalog/products/lookup", params={"code": "B-BAR"}, headers=a)
    assert lookup.status_code == 404


def test_cannot_modify_other_tenants_product(client: TestClient, two_tenants: Any) -> None:
    a, b, b_product = two_tenants
    pid = b_product["id"]
    assert (
        client.patch(
            f"/api/v1/catalog/products/{pid}", json={"price_minor": 1}, headers=a
        ).status_code
        == 404
    )
    adjust = {"product_id": pid, "quantity_delta": -5, "reason": "lost"}
    assert client.post("/api/v1/inventory/adjustments", json=adjust, headers=a).status_code == 404
    upload = {"content_type": "image/png", "size_bytes": 10}
    assert (
        client.post(
            f"/api/v1/catalog/products/{pid}/image-upload", json=upload, headers=a
        ).status_code
        == 404
    )
    still = client.get(f"/api/v1/catalog/products/{pid}", headers=b).json()
    assert (still["price_minor"], still["stock_quantity"]) == (10_000, 10)


def test_same_sku_allowed_in_different_tenants(
    client: TestClient, two_tenants: Any, make_product: Callable[..., dict[str, Any]]
) -> None:
    a, _, _ = two_tenants
    assert make_product(a, sku="B-SKU", barcode="B-BAR")["sku"] == "B-SKU"


def test_cannot_sell_other_tenants_product(client: TestClient, two_tenants: Any) -> None:
    a, _, b_product = two_tenants
    sale = {
        "id": str(uuid.uuid4()),
        "lines": [{"product_id": b_product["id"], "quantity": 1, "unit_price_minor": 10_000}],
        "payment_method": "cash",
        "amount_tendered_minor": 10_000,
        "expected_total_minor": 10_000,
    }
    response = client.post(
        "/api/v1/sales", json=sale, headers={**a, "Idempotency-Key": str(uuid.uuid4())}
    )
    assert response.status_code == 422


def test_tenant_comes_from_token_not_request(client: TestClient, two_tenants: Any) -> None:
    a, _, _ = two_tenants
    # Extra fields (e.g. a smuggled tenant_id) are rejected, never honoured.
    body = {"name": "x", "price_minor": 1, "tenant_id": str(uuid.uuid4())}
    assert client.post("/api/v1/catalog/products", json=body, headers=a).status_code == 422


def test_export_contains_only_own_data(
    client: TestClient,
    two_tenants: Any,
    make_product: Callable[..., dict[str, Any]],
    queue: InMemoryQueue,
    storage: InMemoryStorage,
) -> None:
    a, _, _ = two_tenants
    make_product(a, name="A visible product")
    job = client.post("/api/v1/exports", json={"kind": "products"}, headers=a).json()
    for message in queue.messages:
        handle_message(message)
    done = client.get(f"/api/v1/exports/{job['id']}", headers=a).json()
    assert done["status"] == "succeeded"
    (key,) = [k for k in storage.objects if "/exports/" in k]
    content = storage.objects[key].decode("utf-8-sig")
    assert "A visible product" in content
    assert "B secret product" not in content


def test_rls_blocks_queries_without_tenant_context(two_tenants: Any) -> None:
    """Defense in depth: as the app role, a query that forgets its tenant filter sees nothing."""
    engine = create_engine(get_settings().sqlalchemy_url)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM products")).scalar_one() == 0
        assert conn.execute(text("SELECT count(*) FROM tenants")).scalar_one() == 0
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(uuid.uuid4())})
        assert conn.execute(text("SELECT count(*) FROM products")).scalar_one() == 0
    engine.dispose()


def test_rls_rejects_cross_tenant_insert(two_tenants: Any) -> None:
    engine = create_engine(get_settings().sqlalchemy_url)
    with engine.connect() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(uuid.uuid4())})
        with pytest.raises(Exception, match="row-level security"):
            conn.execute(
                text(
                    "INSERT INTO categories (id, tenant_id, name) "
                    "VALUES (gen_random_uuid(), gen_random_uuid(), 'x')"
                )
            )
    engine.dispose()
