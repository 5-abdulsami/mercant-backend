from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.api.deps import DbSession, Paging, Storage, authorize
from app.core.pagination import Page
from app.core.security.permissions import Permission
from app.core.security.principal import Actor
from app.core.storage import ObjectStorage
from app.domains.catalog import services
from app.domains.catalog.models import Product
from app.domains.catalog.schemas import (
    CategoryIn,
    CategoryOut,
    ImageUploadRequest,
    PresignedUploadOut,
    ProductCreate,
    ProductImageConfirm,
    ProductOut,
    ProductUpdate,
)
from app.domains.entitlements.modules import ModuleKey
from app.domains.inventory import services as inventory

router = APIRouter(prefix="/catalog", tags=["catalog"])

CanRead = Annotated[Actor, Depends(authorize(Permission.CATALOG_READ, module=ModuleKey.CATALOG))]
CanWrite = Annotated[Actor, Depends(authorize(Permission.CATALOG_WRITE, module=ModuleKey.CATALOG))]


def _present(
    db: Session, actor: Actor, storage: ObjectStorage, products: Sequence[Product]
) -> list[ProductOut]:
    """Compose catalog + inventory views for the API (domains stay independent)."""
    names = services.category_names(db, actor)
    qty = inventory.quantities(db, actor.tenant_id, actor.branch_id, [p.id for p in products])
    return [
        services.to_product_out(
            p,
            actor,
            storage,
            category_name=names.get(p.category_id) if p.category_id else None,
            stock_quantity=qty.get(p.id) if p.track_inventory else None,
        )
        for p in products
    ]


# --- Categories -----------------------------------------------------------------------------


@router.get("/categories", response_model=list[CategoryOut])
def list_categories(db: DbSession, actor: CanRead) -> list[CategoryOut]:
    return services.list_categories(db, actor)


@router.post("/categories", response_model=CategoryOut, status_code=status.HTTP_201_CREATED)
def create_category(db: DbSession, actor: CanWrite, body: CategoryIn) -> CategoryOut:
    return services.create_category(db, actor, body)


@router.patch("/categories/{category_id}", response_model=CategoryOut)
def rename_category(
    db: DbSession, actor: CanWrite, category_id: uuid.UUID, body: CategoryIn
) -> CategoryOut:
    return services.rename_category(db, actor, category_id, body)


@router.delete("/categories/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_category(db: DbSession, actor: CanWrite, category_id: uuid.UUID) -> Response:
    services.delete_category(db, actor, category_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Products -------------------------------------------------------------------------------


@router.get("/products", response_model=Page[ProductOut])
def list_products(
    db: DbSession,
    actor: CanRead,
    storage: Storage,
    paging: Paging,
    q: Annotated[str | None, Query(max_length=100)] = None,
    category_id: uuid.UUID | None = None,
    include_inactive: bool = False,
) -> Page[ProductOut]:
    items, next_cursor = services.list_products(
        db,
        actor,
        q=q,
        category_id=category_id,
        include_inactive=include_inactive,
        cursor=paging.cursor,
        limit=paging.limit,
    )
    return Page(items=_present(db, actor, storage, items), next_cursor=next_cursor)


@router.get(
    "/products/search",
    response_model=list[ProductOut],
    summary="Fast POS search by name, SKU or barcode (active products)",
)
def search_products(
    db: DbSession,
    actor: CanRead,
    storage: Storage,
    q: Annotated[str, Query(min_length=1, max_length=100)],
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> list[ProductOut]:
    return _present(db, actor, storage, services.search_products(db, actor, q, limit))


@router.get(
    "/products/lookup",
    response_model=ProductOut,
    summary="Exact barcode/SKU lookup (barcode scanners)",
)
def lookup_product(
    db: DbSession,
    actor: CanRead,
    storage: Storage,
    code: Annotated[str, Query(min_length=1, max_length=64)],
) -> ProductOut:
    return _present(db, actor, storage, [services.lookup_by_code(db, actor, code)])[0]


@router.get("/products/{product_id}", response_model=ProductOut)
def get_product(
    db: DbSession, actor: CanRead, storage: Storage, product_id: uuid.UUID
) -> ProductOut:
    return _present(db, actor, storage, [services.get_product_or_404(db, actor, product_id)])[0]


@router.post("/products", response_model=ProductOut, status_code=status.HTTP_201_CREATED)
def create_product(
    db: DbSession, actor: CanWrite, storage: Storage, body: ProductCreate
) -> ProductOut:
    product = services.create_product(db, actor, body)
    if body.initial_stock and product.track_inventory:
        inventory.set_quantity(
            db,
            tenant_id=actor.tenant_id,
            branch_id=actor.branch_id,
            actor_user_id=actor.user_id,
            product=product,
            target=body.initial_stock,
            reason="initial",
            reference_type="product",
            reference_id=str(product.id),
        )
    return _present(db, actor, storage, [product])[0]


@router.patch("/products/{product_id}", response_model=ProductOut)
def update_product(
    db: DbSession, actor: CanWrite, storage: Storage, product_id: uuid.UUID, body: ProductUpdate
) -> ProductOut:
    return _present(db, actor, storage, [services.update_product(db, actor, product_id, body)])[0]


@router.post(
    "/products/{product_id}/image-upload",
    response_model=PresignedUploadOut,
    summary="Get a presigned S3 POST for a product image",
)
def request_image_upload(
    db: DbSession,
    actor: CanWrite,
    storage: Storage,
    product_id: uuid.UUID,
    body: ImageUploadRequest,
) -> PresignedUploadOut:
    return services.request_image_upload(db, actor, storage, product_id, body)


@router.put("/products/{product_id}/image", response_model=ProductOut)
def confirm_image(
    db: DbSession,
    actor: CanWrite,
    storage: Storage,
    product_id: uuid.UUID,
    body: ProductImageConfirm,
) -> ProductOut:
    product = services.confirm_image(db, actor, storage, product_id, body.object_key)
    return _present(db, actor, storage, [product])[0]


@router.delete("/products/{product_id}/image", response_model=ProductOut)
def remove_image(
    db: DbSession, actor: CanWrite, storage: Storage, product_id: uuid.UUID
) -> ProductOut:
    return _present(db, actor, storage, [services.remove_image(db, actor, product_id)])[0]
