"""Sale creation: transactionality, idempotency, stock, receipts, price validation."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.events.publisher import InMemoryPublisher

pytestmark = pytest.mark.integration


def sale_body(product: dict[str, Any], qty: int = 1, **overrides: Any) -> dict[str, Any]:
    total = product["price_minor"] * qty
    return {
        "id": str(uuid.uuid4()),
        "lines": [
            {
                "product_id": product["id"],
                "quantity": qty,
                "unit_price_minor": product["price_minor"],
            }
        ],
        "payment_method": "cash",
        "amount_tendered_minor": total,
        "expected_total_minor": total,
        **overrides,
    }


def post_sale(
    client: TestClient, headers: dict[str, str], body: dict[str, Any], key: str | None = None
) -> Any:
    return client.post(
        "/api/v1/sales", json=body, headers={**headers, "Idempotency-Key": key or str(uuid.uuid4())}
    )


@pytest.fixture
def shop(
    onboard: Callable[..., dict[str, str]], make_product: Callable[..., dict[str, Any]]
) -> tuple[dict[str, str], dict[str, Any]]:
    owner = onboard("owner@example.com")
    return owner, make_product(
        owner, name="Cable", price_minor=45_000, initial_stock=10, low_stock_threshold=3
    )


def stock_of(client: TestClient, headers: dict[str, str], product_id: str) -> int:
    return int(
        client.get(f"/api/v1/catalog/products/{product_id}", headers=headers).json()[
            "stock_quantity"
        ]
    )


def test_sale_records_items_stock_and_receipt(
    client: TestClient, shop: Any, publisher: InMemoryPublisher
) -> None:
    owner, product = shop
    body = sale_body(product, qty=2, amount_tendered_minor=100_000)
    response = post_sale(client, owner, body)
    assert response.status_code == 201, response.text
    sale = response.json()
    assert sale["receipt_number"] == "R1-000001"
    assert (sale["total_minor"], sale["change_minor"]) == (90_000, 10_000)
    assert sale["items"][0]["product_name"] == "Cable"
    assert stock_of(client, owner, product["id"]) == 8
    assert [e.type for e in publisher.events] == ["sale.completed"]

    second = post_sale(client, owner, sale_body(product)).json()
    assert second["receipt_number"] == "R1-000002"

    movements = client.get("/api/v1/inventory/movements", headers=owner).json()["items"]
    assert [m["reason"] for m in movements][:2] == ["sale", "sale"]


def test_replay_returns_original_and_creates_no_duplicate(client: TestClient, shop: Any) -> None:
    owner, product = shop
    body = sale_body(product, qty=1)
    key = str(uuid.uuid4())
    first = post_sale(client, owner, body, key)
    replay = post_sale(client, owner, body, key)
    assert first.status_code == replay.status_code == 201
    assert first.json() == replay.json()
    assert stock_of(client, owner, product["id"]) == 9
    assert len(client.get("/api/v1/sales", headers=owner).json()["items"]) == 1


def test_key_reuse_with_different_body_rejected(client: TestClient, shop: Any) -> None:
    owner, product = shop
    key = str(uuid.uuid4())
    assert post_sale(client, owner, sale_body(product), key).status_code == 201
    response = post_sale(client, owner, sale_body(product, qty=2), key)
    assert response.status_code == 422
    assert response.json()["code"] == "idempotency_key_reused"


def test_same_sale_id_with_new_key_rejected(client: TestClient, shop: Any) -> None:
    owner, product = shop
    body = sale_body(product)
    assert post_sale(client, owner, body).status_code == 201
    assert post_sale(client, owner, body).status_code == 409


def test_missing_idempotency_key_rejected(client: TestClient, shop: Any) -> None:
    owner, product = shop
    response = client.post("/api/v1/sales", json=sale_body(product), headers=owner)
    assert response.status_code == 422


def test_concurrent_duplicate_submissions_create_one_sale(client: TestClient, shop: Any) -> None:
    owner, product = shop
    body = sale_body(product)
    key = str(uuid.uuid4())
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: post_sale(client, owner, body, key), range(4)))
    assert {r.status_code for r in results} == {201}
    assert len({r.json()["receipt_number"] for r in results}) == 1
    assert stock_of(client, owner, product["id"]) == 9


def test_insufficient_stock_rolls_back_everything(client: TestClient, shop: Any) -> None:
    owner, product = shop
    response = post_sale(client, owner, sale_body(product, qty=11))
    assert response.status_code == 422
    assert response.json()["code"] == "insufficient_stock"
    assert stock_of(client, owner, product["id"]) == 10
    assert client.get("/api/v1/sales", headers=owner).json()["items"] == []
    # the failed attempt did not consume a receipt number
    assert post_sale(client, owner, sale_body(product)).json()["receipt_number"] == "R1-000001"


def test_negative_stock_allowed_when_tenant_opts_in(client: TestClient, shop: Any) -> None:
    owner, product = shop
    client.patch("/api/v1/settings", json={"allow_negative_stock": True}, headers=owner)
    assert post_sale(client, owner, sale_body(product, qty=12)).status_code == 201
    assert stock_of(client, owner, product["id"]) == -2


def test_changed_price_detected(client: TestClient, shop: Any) -> None:
    owner, product = shop
    client.patch(
        f"/api/v1/catalog/products/{product['id']}", json={"price_minor": 50_000}, headers=owner
    )
    response = post_sale(client, owner, sale_body(product))
    assert response.status_code == 409
    assert response.json()["code"] == "price_changed"
    assert response.json()["products"][0]["price_minor"] == 50_000


def test_client_total_is_not_authoritative(client: TestClient, shop: Any) -> None:
    owner, product = shop
    client.patch("/api/v1/settings", json={"tax_rate_bp": 1700}, headers=owner)
    response = post_sale(client, owner, sale_body(product))
    assert response.status_code == 409
    assert response.json()["code"] == "totals_mismatch"
    assert response.json()["server_total_minor"] == 45_000 + 7_650


def test_card_payment_cannot_include_change(client: TestClient, shop: Any) -> None:
    owner, product = shop
    body = sale_body(product, payment_method="card", amount_tendered_minor=50_000)
    assert post_sale(client, owner, body).status_code == 422


def test_low_stock_event_emitted_once_on_crossing(
    client: TestClient, shop: Any, publisher: InMemoryPublisher
) -> None:
    owner, product = shop
    post_sale(client, owner, sale_body(product, qty=7))  # 10 -> 3 (threshold 3): crosses
    post_sale(client, owner, sale_body(product, qty=1))  # 3 -> 2: already low, no new alert
    low = [e for e in publisher.events if e.type == "stock.low"]
    assert len(low) == 1
    assert low[0].data["quantity"] == 3
