"""Authorization boundaries: roles, entitlements, tenant status and platform administration."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.cli import create_platform_admin

pytestmark = pytest.mark.integration

Login = Callable[[str], dict[str, str]]


@pytest.fixture
def team(
    client: TestClient, onboard: Callable[..., dict[str, str]], login: Login
) -> dict[str, Any]:
    owner = onboard("owner@example.com")
    for email, role in (
        ("manager@example.com", "manager"),
        ("cashier@example.com", "cashier"),
        ("cashier2@example.com", "cashier"),
    ):
        r = client.post(
            "/api/v1/users", json={"email": email, "full_name": role, "role": role}, headers=owner
        )
        assert r.status_code == 201, r.text
    return {
        "owner": owner,
        "manager": login("manager@example.com"),
        "cashier": login("cashier@example.com"),
        "cashier2": login("cashier2@example.com"),
    }


def test_me_reports_role_and_permissions(client: TestClient, team: dict[str, Any]) -> None:
    me = client.get("/api/v1/me", headers=team["cashier"]).json()
    assert me["role"] == "cashier"
    assert "sales:create" in me["permissions"]
    assert "catalog:write" not in me["permissions"]
    assert me["pos_register"]["code"] == 1


def test_cashier_limits(
    client: TestClient, team: dict[str, Any], make_product: Callable[..., dict[str, Any]]
) -> None:
    cashier = team["cashier"]
    product = make_product(team["owner"], cost_minor=500)
    assert (
        client.post(
            "/api/v1/catalog/products", json={"name": "x", "price_minor": 1}, headers=cashier
        ).status_code
        == 403
    )
    assert client.get("/api/v1/users", headers=cashier).status_code == 403
    assert client.get("/api/v1/reports/dashboard", headers=cashier).status_code == 403
    assert (
        client.patch("/api/v1/settings", json={"name": "Hacked"}, headers=cashier).status_code
        == 403
    )
    seen = client.get(f"/api/v1/catalog/products/{product['id']}", headers=cashier).json()
    assert seen["cost_minor"] is None  # cost price hidden from cashiers


def test_cashier_sees_only_own_sales(
    client: TestClient, team: dict[str, Any], make_product: Callable[..., dict[str, Any]]
) -> None:
    product = make_product(team["owner"])

    def sell(headers: dict[str, str]) -> str:
        body = {
            "id": str(uuid.uuid4()),
            "lines": [{"product_id": product["id"], "quantity": 1, "unit_price_minor": 10_000}],
            "payment_method": "cash",
            "amount_tendered_minor": 10_000,
            "expected_total_minor": 10_000,
        }
        r = client.post(
            "/api/v1/sales", json=body, headers={**headers, "Idempotency-Key": str(uuid.uuid4())}
        )
        assert r.status_code == 201, r.text
        return str(r.json()["id"])

    mine, theirs = sell(team["cashier"]), sell(team["cashier2"])
    listed = client.get("/api/v1/sales", headers=team["cashier"]).json()["items"]
    assert [s["id"] for s in listed] == [mine]
    assert client.get(f"/api/v1/sales/{theirs}", headers=team["cashier"]).status_code == 404
    assert len(client.get("/api/v1/sales", headers=team["manager"]).json()["items"]) == 2


def test_manager_can_only_manage_cashiers(client: TestClient, team: dict[str, Any]) -> None:
    manager = team["manager"]
    r = client.post(
        "/api/v1/users",
        json={"email": "m2@example.com", "full_name": "M", "role": "manager"},
        headers=manager,
    )
    assert r.status_code == 403
    r = client.post(
        "/api/v1/users",
        json={"email": "c3@example.com", "full_name": "C", "role": "cashier"},
        headers=manager,
    )
    assert r.status_code == 201


def test_owner_cannot_be_demoted_and_no_second_owner(
    client: TestClient, team: dict[str, Any]
) -> None:
    members = client.get("/api/v1/users", headers=team["owner"]).json()
    owner_member = next(m for m in members if m["role"] == "business_owner")
    manager_member = next(m for m in members if m["role"] == "manager")
    assert (
        client.patch(
            f"/api/v1/users/{owner_member['membership_id']}",
            json={"role": "cashier"},
            headers=team["manager"],
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/users/{manager_member['membership_id']}",
            json={"role": "business_owner"},
            headers=team["owner"],
        ).status_code
        == 403
    )


def test_deactivated_member_loses_access(client: TestClient, team: dict[str, Any]) -> None:
    members = client.get("/api/v1/users", headers=team["owner"]).json()
    cashier = next(m for m in members if m["email"] == "cashier@example.com")
    r = client.patch(
        f"/api/v1/users/{cashier['membership_id']}",
        json={"is_active": False},
        headers=team["owner"],
    )
    assert r.status_code == 200
    assert client.get("/api/v1/catalog/products", headers=team["cashier"]).status_code == 403


def test_staff_member_can_work_for_two_businesses(
    client: TestClient,
    team: dict[str, Any],
    onboard: Callable[..., dict[str, str]],
    make_product: Callable[..., dict[str, Any]],
) -> None:
    other = onboard("other-owner@example.com", "Other Shop")
    make_product(other, name="Other shop secret")
    r = client.post(
        "/api/v1/users",
        json={"email": "cashier@example.com", "full_name": "C", "role": "manager"},
        headers=other,
    )
    assert r.status_code == 201
    # adding the same person twice to the same business is still a conflict
    again = client.post(
        "/api/v1/users",
        json={"email": "cashier@example.com", "full_name": "C", "role": "cashier"},
        headers=other,
    )
    assert again.status_code == 409

    cashier = team["cashier"]
    me = client.get("/api/v1/me", headers=cashier).json()
    assert {b["name"] for b in me["businesses"]} == {"Test Shop", "Other Shop"}
    # default = oldest membership; role and data are scoped to that business
    assert (me["tenant"]["name"], me["role"]) == ("Test Shop", "cashier")
    names = [
        p["name"] for p in client.get("/api/v1/catalog/products", headers=cashier).json()["items"]
    ]
    assert "Other shop secret" not in names

    other_id = next(b["tenant_id"] for b in me["businesses"] if b["name"] == "Other Shop")
    switched = client.put(
        "/api/v1/me/active-business", json={"tenant_id": other_id}, headers=cashier
    ).json()
    assert (switched["tenant"]["name"], switched["role"]) == ("Other Shop", "manager")
    names = [
        p["name"] for p in client.get("/api/v1/catalog/products", headers=cashier).json()["items"]
    ]
    assert names == ["Other shop secret"]
    # manager rights apply only in the business where the person is a manager
    assert client.get("/api/v1/users", headers=cashier).status_code == 200


def test_cannot_switch_to_a_business_you_do_not_belong_to(
    client: TestClient, team: dict[str, Any], onboard: Callable[..., dict[str, str]]
) -> None:
    stranger = onboard("stranger@example.com", "Stranger Shop")
    stranger_id = client.get("/api/v1/me", headers=stranger).json()["tenant"]["id"]
    r = client.put(
        "/api/v1/me/active-business", json={"tenant_id": stranger_id}, headers=team["owner"]
    )
    assert r.status_code == 404
    me = client.get("/api/v1/me", headers=team["owner"]).json()
    assert me["tenant"]["name"] == "Test Shop"
    assert [b["name"] for b in me["businesses"]] == ["Test Shop"]


def test_deactivated_membership_falls_back_to_remaining_business(
    client: TestClient, team: dict[str, Any], onboard: Callable[..., dict[str, str]]
) -> None:
    other = onboard("other-owner@example.com", "Other Shop")
    client.post(
        "/api/v1/users",
        json={"email": "cashier@example.com", "full_name": "C", "role": "cashier"},
        headers=other,
    )
    members = client.get("/api/v1/users", headers=team["owner"]).json()
    cashier = next(m for m in members if m["email"] == "cashier@example.com")
    client.patch(
        f"/api/v1/users/{cashier['membership_id']}",
        json={"is_active": False},
        headers=team["owner"],
    )
    me = client.get("/api/v1/me", headers=team["cashier"]).json()
    assert me["tenant"]["name"] == "Other Shop"
    assert [b["name"] for b in me["businesses"]] == ["Other Shop"]


def test_plan_user_limit(client: TestClient, team: dict[str, Any]) -> None:
    # starter plan allows 5 active users; the team already has 4
    r = client.post(
        "/api/v1/users",
        json={"email": "x@example.com", "full_name": "X", "role": "cashier"},
        headers=team["owner"],
    )
    assert r.status_code == 201
    r = client.post(
        "/api/v1/users",
        json={"email": "y@example.com", "full_name": "Y", "role": "cashier"},
        headers=team["owner"],
    )
    assert r.status_code == 403
    assert r.json()["code"] == "plan_limit_exceeded"


def test_onboarding_and_owner_opening_a_second_business(
    client: TestClient,
    login: Login,
    onboard: Callable[..., dict[str, str]],
    make_product: Callable[..., dict[str, Any]],
) -> None:
    fresh = login("fresh@example.com")
    assert client.get("/api/v1/me", headers=fresh).json()["needs_onboarding"] is True
    r = client.get("/api/v1/catalog/products", headers=fresh)
    assert r.json()["code"] == "onboarding_required"
    onboard("fresh@example.com", "First Shop")
    make_product(fresh, name="First shop item")

    second = client.post(
        "/api/v1/onboarding",
        json={"business_name": "Second Shop", "owner_name": "O"},
        headers=fresh,
    )
    assert second.status_code == 201
    me = second.json()
    assert me["tenant"]["name"] == "Second Shop"  # new business becomes active
    assert me["role"] == "business_owner"
    assert {b["name"] for b in me["businesses"]} == {"First Shop", "Second Shop"}
    assert client.get("/api/v1/catalog/products", headers=fresh).json()["items"] == []


def test_unauthenticated_and_bad_tokens(client: TestClient) -> None:
    assert client.get("/api/v1/me").status_code == 401
    bad = {"Authorization": "Bearer not-a-jwt"}
    assert client.get("/api/v1/me", headers=bad).status_code == 401


def test_platform_admin_flow(
    client: TestClient, login: Login, onboard: Callable[..., dict[str, str]]
) -> None:
    owner = onboard("owner@example.com", "Platform Test Shop")
    assert client.get("/api/v1/platform/tenants", headers=owner).status_code == 403
    create_platform_admin("admin@example.com", "Admin")
    admin = login("admin@example.com")

    tenants = client.get("/api/v1/platform/tenants", headers=admin).json()["items"]
    assert [t["name"] for t in tenants] == ["Platform Test Shop"]
    tenant_id = tenants[0]["id"]
    detail = client.get(f"/api/v1/platform/tenants/{tenant_id}", headers=admin).json()
    assert detail["owner_email"] == "owner@example.com"
    assert detail["plan_code"] == "starter"

    # disabling a module is enforced on the tenant's API immediately
    r = client.put(
        f"/api/v1/platform/tenants/{tenant_id}/modules",
        json={"modules": {"reports": False}},
        headers=admin,
    )
    assert r.status_code == 200
    assert (
        client.get("/api/v1/reports/dashboard", headers=owner).json()["code"]
        == "module_not_enabled"
    )
    # dependencies are validated
    r = client.put(
        f"/api/v1/platform/tenants/{tenant_id}/modules",
        json={"modules": {"sales": False}},
        headers=admin,
    )
    assert r.status_code == 422

    r = client.put(
        f"/api/v1/platform/tenants/{tenant_id}/subscription",
        json={"plan_code": "standard", "status": "active"},
        headers=admin,
    )
    assert r.json()["plan_code"] == "standard"

    r = client.put(
        f"/api/v1/platform/tenants/{tenant_id}/status",
        json={"status": "suspended", "reason": "Unpaid invoice"},
        headers=admin,
    )
    assert r.json()["status"] == "suspended"
    assert (
        client.get("/api/v1/catalog/products", headers=owner).json()["code"] == "tenant_suspended"
    )
    assert client.get("/api/v1/me", headers=owner).json()["tenant"]["status"] == "suspended"
