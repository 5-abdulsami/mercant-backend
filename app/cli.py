"""Operational CLI.

uv run python -m app.cli create-platform-admin --email admin@example.com --name "Admin"
uv run python -m app.cli seed-demo        # local only: demo business, staff, products, sales
uv run python -m app.cli rollup [--days 30]
uv run python -m app.cli cleanup
"""

from __future__ import annotations

import argparse
import random
import uuid

from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import enable_rls_bypass, session_scope, set_tenant_context
from app.core.logging import configure_logging
from app.core.security.identity import ExternalIdentity, MockIdentityProvider, get_identity_provider
from app.core.storage import get_storage
from app.domains.audit.services import record_audit
from app.domains.catalog.schemas import CategoryIn, ProductCreate
from app.domains.catalog.services import create_category, create_product
from app.domains.inventory.services import set_quantity
from app.domains.sales.calculations import LineInput, compute_totals
from app.domains.sales.schemas import SaleCreate, SaleLineIn
from app.domains.sales.services import create_sale
from app.domains.tenants.schemas import OnboardingRequest
from app.domains.tenants.services import onboard_business
from app.domains.users.models import User
from app.domains.users.schemas import MemberCreate
from app.domains.users.services import add_member, build_actor, resolve_identity
from app.scheduled import run_cleanup, run_nightly_rollups

DEMO_OWNER = "owner@example.com"
DEMO_CASHIER = "cashier@example.com"

DEMO_PRODUCTS = [
    ("Mobile Accessories", "USB-C Cable 1m", "CAB-USBC-1M", "8960000000011", 45000, 28000, 40),
    ("Mobile Accessories", "Fast Charger 25W", "CHG-25W", "8960000000028", 249900, 180000, 15),
    (
        "Mobile Accessories",
        "Tempered Glass (Universal)",
        "GLS-UNI",
        "8960000000035",
        35000,
        9000,
        60,
    ),
    ("Mobile Accessories", "Silicone Phone Case", "CASE-SIL", "8960000000042", 79900, 35000, 25),
    ("Audio", "Wireless Earbuds", "AUD-EARBUDS", "8960000000059", 549900, 390000, 8),
    ("Audio", "Bluetooth Speaker Mini", "AUD-SPK-MINI", "8960000000066", 399900, 270000, 4),
    ("Computer", "Wireless Mouse", "PC-MOUSE-W", "8960000000073", 129900, 80000, 20),
    ("Computer", "USB Flash Drive 64GB", "PC-USB-64", "8960000000080", 189900, 130000, 30),
    ("Computer", "Laptop Cooling Pad", "PC-COOL-PAD", "8960000000097", 349900, 240000, 3),
    ("Power", "Power Bank 10000mAh", "PWR-10K", "8960000000103", 479900, 350000, 10),
    ("Power", "AA Batteries (4 pack)", "PWR-AA4", "8960000000110", 52000, 36000, 50),
    ("Power", "Extension Board 4-way", "PWR-EXT4", "8960000000127", 189900, 120000, 12),
]


def create_platform_admin(email: str, name: str) -> None:
    email = email.strip().lower()
    with session_scope() as session:
        enable_rls_bypass(session)
        user = session.execute(select(User).where(User.email == email)).scalar_one_or_none()
        if user is None:
            subject = (
                MockIdentityProvider.subject_for(email)
                if get_settings().auth_provider == "mock"
                else get_identity_provider().create_user(email, name)
            )
            user = User(external_subject=subject, email=email, full_name=name)
            session.add(user)
            session.flush()
        user.is_platform_admin = True
        record_audit(
            session,
            tenant_id=None,
            actor_user_id=None,
            action="platform.admin_granted",
            entity_type="user",
            entity_id=user.id,
        )
    print(f"Platform admin ready: {email}")


def seed_demo() -> None:
    settings = get_settings()
    if not settings.is_local or settings.auth_provider != "mock":
        raise SystemExit("seed-demo only runs locally with the mock identity provider")
    owner_identity = ExternalIdentity(MockIdentityProvider.subject_for(DEMO_OWNER), DEMO_OWNER)

    with session_scope() as session:
        if resolve_identity(session, owner_identity).membership is not None:
            print("Demo business already exists")
            return
        tenant, _ = onboard_business(
            session,
            owner_identity,
            OnboardingRequest(
                business_name="Demo Electronics",
                owner_name="Demo Owner",
                phone="+92 300 0000000",
                address="Shop 12, Hall Road, Lahore",
            ),
        )
        tenant_id = tenant.id

    rng = random.Random(42)  # noqa: S311 - demo data
    with session_scope() as session:
        set_tenant_context(session, tenant_id)
        actor = build_actor(session, resolve_identity(session, owner_identity))
        add_member(
            session,
            actor,
            get_identity_provider(),
            MemberCreate(email=DEMO_CASHIER, full_name="Demo Cashier", role="cashier"),
        )
        categories: dict[str, uuid.UUID] = {}
        products = []
        for cat, name, sku, barcode, price, cost, qty in DEMO_PRODUCTS:
            if cat not in categories:
                categories[cat] = create_category(session, actor, CategoryIn(name=cat)).id
            product = create_product(
                session,
                actor,
                ProductCreate(
                    name=name,
                    sku=sku,
                    barcode=barcode,
                    category_id=categories[cat],
                    price_minor=price,
                    cost_minor=cost,
                    low_stock_threshold=5,
                ),
            )
            set_quantity(
                session,
                tenant_id=tenant_id,
                branch_id=actor.branch_id,
                actor_user_id=actor.user_id,
                product=product,
                target=qty + 30,
                reason="initial",
                reference_type="product",
                reference_id=str(product.id),
            )
            products.append(product)

        for _ in range(25):
            picks = rng.sample(products, k=rng.randint(1, 3))
            lines = [
                SaleLineIn(
                    product_id=p.id, quantity=rng.randint(1, 2), unit_price_minor=p.price_minor
                )
                for p in picks
            ]
            total = compute_totals(
                [LineInput(li.unit_price_minor, li.quantity) for li in lines]
            ).total_minor
            create_sale(
                session,
                actor,
                SaleCreate(
                    id=uuid.uuid4(),
                    lines=lines,
                    payment_method=rng.choice(["cash", "card"]),
                    amount_tendered_minor=total,
                    expected_total_minor=total,
                ),
                f"seed-{uuid.uuid4()}",
            )
    print(f"Demo business seeded. Log in as {DEMO_OWNER} or {DEMO_CASHIER}")


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, "console", "mercant-cli")
    parser = argparse.ArgumentParser(prog="mercant")
    sub = parser.add_subparsers(dest="command", required=True)
    admin = sub.add_parser("create-platform-admin")
    admin.add_argument("--email", required=True)
    admin.add_argument("--name", default="Platform Admin")
    sub.add_parser("seed-demo")
    rollup = sub.add_parser("rollup")
    rollup.add_argument("--days", type=int, default=2)
    sub.add_parser("cleanup")
    args = parser.parse_args()

    if args.command == "create-platform-admin":
        create_platform_admin(args.email, args.name)
    elif args.command == "seed-demo":
        seed_demo()
    elif args.command == "rollup":
        print(run_nightly_rollups(days=args.days))
    elif args.command == "cleanup":
        print(run_cleanup(get_storage()))


if __name__ == "__main__":
    main()
