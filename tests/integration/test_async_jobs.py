"""CSV import/export jobs, notifications consumer, rollups and cleanup."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from app.core.clock import utcnow
from app.core.database import enable_rls_bypass, session_scope
from app.core.queue import InMemoryQueue
from app.core.storage import InMemoryStorage
from app.domains.imports_exports.models import ExportJob
from app.domains.notifications.email import InMemoryEmailSender
from app.domains.notifications.services import handle_event
from app.events.publisher import InMemoryPublisher
from app.scheduled import run_cleanup, run_nightly_rollups
from workers.import_export_worker.handler import handle_message

pytestmark = pytest.mark.integration

CSV = (
    "name,sku,barcode,category,price,cost,quantity,low_stock_threshold,active\n"
    "Cable,CAB-1,111,Cables,450.00,300,25,5,yes\n"
    "Charger,CHG-1,,Chargers,2499.5,,10,,yes\n"
    "Broken,,,,not-a-price,,1,,yes\n"
    "Dup barcode,CAB-2,111,,10,,1,,yes\n"
)


def run_import(
    client: TestClient,
    headers: dict[str, str],
    storage: InMemoryStorage,
    queue: InMemoryQueue,
    content: str,
) -> dict[str, Any]:
    created = client.post(
        "/api/v1/imports",
        json={"filename": "products.csv", "size_bytes": len(content)},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    job_id = created.json()["job"]["id"]
    storage.put_bytes(created.json()["upload"]["object_key"], content.encode(), "text/csv")
    started = client.post(f"/api/v1/imports/{job_id}/start", headers=headers)
    assert started.json()["status"] == "queued"
    for message in list(queue.messages):
        handle_message(message)
    queue.messages.clear()
    return dict(client.get(f"/api/v1/imports/{job_id}", headers=headers).json())


def test_import_products_with_row_errors(
    client: TestClient,
    onboard: Callable[..., dict[str, str]],
    storage: InMemoryStorage,
    queue: InMemoryQueue,
    publisher: InMemoryPublisher,
) -> None:
    owner = onboard("owner@example.com")
    job = run_import(client, owner, storage, queue, CSV)
    assert job["status"] == "succeeded"
    assert (job["total_rows"], job["succeeded_rows"], job["failed_rows"]) == (4, 2, 2)
    assert {e["row"] for e in job["row_errors"]} == {4, 5}

    products = client.get("/api/v1/catalog/products", headers=owner).json()["items"]
    by_sku = {p["sku"]: p for p in products}
    assert by_sku["CAB-1"]["price_minor"] == 45_000
    assert by_sku["CAB-1"]["stock_quantity"] == 25
    assert by_sku["CAB-1"]["category_name"] == "Cables"
    assert by_sku["CHG-1"]["price_minor"] == 249_950
    assert "import.completed" in [e.type for e in publisher.events]


def test_reimport_is_idempotent(
    client: TestClient,
    onboard: Callable[..., dict[str, str]],
    storage: InMemoryStorage,
    queue: InMemoryQueue,
) -> None:
    owner = onboard("owner@example.com")
    run_import(client, owner, storage, queue, CSV)
    run_import(client, owner, storage, queue, CSV)
    products = client.get("/api/v1/catalog/products", headers=owner).json()["items"]
    assert len(products) == 2
    movements = client.get("/api/v1/inventory/movements", headers=owner).json()["items"]
    assert len(movements) == 2  # second run produced no new stock movements


def test_job_message_redelivery_is_safe(
    client: TestClient,
    onboard: Callable[..., dict[str, str]],
    storage: InMemoryStorage,
    queue: InMemoryQueue,
) -> None:
    owner = onboard("owner@example.com")
    created = client.post(
        "/api/v1/imports", json={"filename": "p.csv", "size_bytes": 10}, headers=owner
    ).json()
    storage.put_bytes(created["upload"]["object_key"], CSV.encode(), "text/csv")
    client.post(f"/api/v1/imports/{created['job']['id']}/start", headers=owner)
    message = queue.messages[0]
    handle_message(message)
    handle_message(message)  # SQS at-least-once delivery
    job = client.get(f"/api/v1/imports/{created['job']['id']}", headers=owner).json()
    assert job["succeeded_rows"] == 2


def test_start_before_upload_is_rejected(
    client: TestClient, onboard: Callable[..., dict[str, str]]
) -> None:
    owner = onboard("owner@example.com")
    created = client.post(
        "/api/v1/imports", json={"filename": "p.csv", "size_bytes": 10}, headers=owner
    ).json()
    r = client.post(f"/api/v1/imports/{created['job']['id']}/start", headers=owner)
    assert r.status_code == 409
    bad = client.post(
        "/api/v1/imports", json={"filename": "p.exe", "size_bytes": 10}, headers=owner
    )
    assert bad.status_code == 422


def test_xlsx_sales_export(
    client: TestClient,
    onboard: Callable[..., dict[str, str]],
    make_product: Callable[..., dict[str, Any]],
    queue: InMemoryQueue,
    storage: InMemoryStorage,
) -> None:
    owner = onboard("owner@example.com")
    product = make_product(owner)
    body = {
        "id": str(uuid.uuid4()),
        "lines": [{"product_id": product["id"], "quantity": 1, "unit_price_minor": 10_000}],
        "payment_method": "cash",
        "amount_tendered_minor": 10_000,
        "expected_total_minor": 10_000,
    }
    client.post("/api/v1/sales", json=body, headers={**owner, "Idempotency-Key": "k-12345678"})
    job = client.post(
        "/api/v1/exports", json={"kind": "sales", "format": "xlsx"}, headers=owner
    ).json()
    assert job["status"] == "queued"
    handle_message(queue.messages[0])
    done = client.get(f"/api/v1/exports/{job['id']}", headers=owner).json()
    assert (done["status"], done["row_count"]) == ("succeeded", 1)
    assert done["download_url"]
    (key,) = [k for k in storage.objects if k.endswith(".xlsx")]
    assert storage.objects[key][:2] == b"PK"  # xlsx is a zip container


def test_notifications_dedupe_and_recipients(
    client: TestClient,
    onboard: Callable[..., dict[str, str]],
    make_product: Callable[..., dict[str, Any]],
    publisher: InMemoryPublisher,
) -> None:
    owner = onboard("owner@example.com")
    make_product(owner, initial_stock=5, low_stock_threshold=5)
    product = make_product(owner, name="Low", initial_stock=6, low_stock_threshold=5)
    client.post(
        "/api/v1/inventory/adjustments",
        json={"product_id": product["id"], "quantity_delta": -1, "reason": "damaged"},
        headers=owner,
    )
    event = next(e for e in publisher.events if e.type == "stock.low")
    sender = InMemoryEmailSender()
    with session_scope() as session:
        assert handle_event(session, event, sender) is True
    with session_scope() as session:
        assert handle_event(session, event, sender) is False  # duplicate delivery
    assert len(sender.sent) == 1
    assert sender.sent[0].to == ("owner@example.com",)
    assert "Low" in sender.sent[0].subject


def test_rollups_and_cleanup(
    client: TestClient,
    onboard: Callable[..., dict[str, str]],
    queue: InMemoryQueue,
    storage: InMemoryStorage,
) -> None:
    owner = onboard("owner@example.com")
    assert run_nightly_rollups()["tenants_ok"] == 1
    dashboard = client.get("/api/v1/reports/dashboard", headers=owner).json()
    assert len(dashboard["last_30_days"]) == 30

    job = client.post("/api/v1/exports", json={"kind": "products"}, headers=owner).json()
    handle_message(queue.messages[0])
    with session_scope() as session:
        enable_rls_bypass(session)
        session.execute(update(ExportJob).values(expires_at=utcnow() - timedelta(minutes=1)))
    result = run_cleanup(storage)
    assert result["exports_expired"] == 1
    assert not [k for k in storage.objects if "/exports/" in k]
    assert client.get(f"/api/v1/exports/{job['id']}", headers=owner).json()["status"] == "expired"
