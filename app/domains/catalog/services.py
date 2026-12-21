from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ConflictError, NotFoundError, ValidationFailedError
from app.core.security.permissions import Permission
from app.core.security.principal import Actor
from app.core.storage import ObjectStorage, assert_tenant_key, tenant_key
from app.domains.audit.services import record_audit
from app.domains.catalog import repositories as repo
from app.domains.catalog.models import Category, Product
from app.domains.catalog.schemas import (
    CategoryIn,
    CategoryOut,
    ImageUploadRequest,
    PresignedUploadOut,
    ProductCreate,
    ProductOut,
    ProductUpdate,
)
from app.domains.subscriptions.services import enforce_limit

_IMAGE_EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}


# --- Images ---------------------------------------------------------------------------------


def product_image_prefix(tenant_id: uuid.UUID, product_id: uuid.UUID) -> tuple[str, ...]:
    return ("products", str(product_id), "original")


def thumbnail_key_for(original_key: str) -> str:
    """tenants/{t}/products/{p}/original/{name}.{ext} -> tenants/{t}/products/{p}/thumb/{name}.webp

    Thumbnails are produced asynchronously by the image_resize Lambda on S3 upload.
    """
    head, _, filename = original_key.rpartition("/original/")
    stem = filename.rsplit(".", 1)[0]
    return f"{head}/thumb/{stem}.webp"


def to_product_out(
    product: Product,
    actor: Actor,
    storage: ObjectStorage,
    *,
    category_name: str | None = None,
    stock_quantity: int | None = None,
) -> ProductOut:
    ttl = get_settings().presigned_url_ttl_seconds * 12  # images: 1h links are fine to cache
    image_url = thumb_url = None
    if product.image_key:
        image_url = storage.presigned_get(product.image_key, ttl)
        thumb_url = storage.presigned_get(thumbnail_key_for(product.image_key), ttl)
    return ProductOut(
        id=product.id,
        name=product.name,
        sku=product.sku,
        barcode=product.barcode,
        category_id=product.category_id,
        category_name=category_name,
        price_minor=product.price_minor,
        cost_minor=product.cost_minor if actor.has(Permission.CATALOG_WRITE) else None,
        low_stock_threshold=product.low_stock_threshold,
        track_inventory=product.track_inventory,
        is_active=product.is_active,
        stock_quantity=stock_quantity,
        image_url=image_url,
        thumbnail_url=thumb_url,
        created_at=product.created_at,
        updated_at=product.updated_at,
    )


def request_image_upload(
    session: Session,
    actor: Actor,
    storage: ObjectStorage,
    product_id: uuid.UUID,
    data: ImageUploadRequest,
) -> PresignedUploadOut:
    settings = get_settings()
    get_product_or_404(session, actor, product_id)
    if data.size_bytes > settings.image_max_bytes:
        raise ValidationFailedError(
            f"Images must be at most {settings.image_max_bytes // (1024 * 1024)} MB"
        )
    key = tenant_key(
        actor.tenant_id,
        *product_image_prefix(actor.tenant_id, product_id),
        f"{uuid.uuid4()}.{_IMAGE_EXTENSIONS[data.content_type]}",
    )
    post = storage.presigned_post(
        key, data.content_type, settings.image_max_bytes, settings.presigned_url_ttl_seconds
    )
    return PresignedUploadOut(
        url=post.url,
        fields=post.fields,
        object_key=key,
        expires_in=settings.presigned_url_ttl_seconds,
        max_bytes=settings.image_max_bytes,
    )


def confirm_image(
    session: Session,
    actor: Actor,
    storage: ObjectStorage,
    product_id: uuid.UUID,
    object_key: str,
) -> Product:
    product = get_product_or_404(session, actor, product_id)
    assert_tenant_key(
        actor.tenant_id, object_key, *product_image_prefix(actor.tenant_id, product_id)
    )
    size = storage.size_of(object_key)
    if size is None:
        raise ValidationFailedError("The image has not been uploaded")
    if size > get_settings().image_max_bytes:
        storage.delete(object_key)
        raise ValidationFailedError("The image is too large")
    product.image_key = object_key
    session.flush()
    return product


def remove_image(session: Session, actor: Actor, product_id: uuid.UUID) -> Product:
    product = get_product_or_404(session, actor, product_id)
    product.image_key = None  # objects are cleaned up by S3 lifecycle rules
    session.flush()
    return product


# --- Products -------------------------------------------------------------------------------


def get_product_or_404(session: Session, actor: Actor, product_id: uuid.UUID) -> Product:
    product = repo.get_product(session, actor.tenant_id, product_id)
    if product is None:
        raise NotFoundError("Product not found")
    return product


def _check_category(session: Session, actor: Actor, category_id: uuid.UUID | None) -> None:
    if category_id is not None and repo.get_category(session, actor.tenant_id, category_id) is None:
        raise ValidationFailedError("Category not found")


def _check_codes(
    session: Session,
    actor: Actor,
    sku: str | None,
    barcode: str | None,
    exclude_id: uuid.UUID | None = None,
) -> None:
    taken = repo.code_taken(
        session, actor.tenant_id, sku=sku, barcode=barcode, exclude_id=exclude_id
    )
    if taken:
        raise ConflictError(f"Another product already uses this {taken.upper()}", field=taken)


def create_product(session: Session, actor: Actor, data: ProductCreate) -> Product:
    enforce_limit(
        session, actor.tenant_id, "products", repo.count_products(session, actor.tenant_id)
    )
    _check_category(session, actor, data.category_id)
    _check_codes(session, actor, data.sku, data.barcode)
    product = Product(
        tenant_id=actor.tenant_id,
        **data.model_dump(exclude={"initial_stock"}),
    )
    try:
        with session.begin_nested():
            session.add(product)
    except IntegrityError as exc:  # concurrent duplicate SKU/barcode
        raise ConflictError("Another product already uses this SKU or barcode") from exc
    session.refresh(product)
    return product


def update_product(
    session: Session, actor: Actor, product_id: uuid.UUID, data: ProductUpdate
) -> Product:
    product = get_product_or_404(session, actor, product_id)
    changes = data.model_dump(exclude_unset=True)
    for required in ("name", "price_minor", "track_inventory", "is_active"):
        if required in changes and changes[required] is None:
            raise ValidationFailedError(f"{required} cannot be null")
    if "category_id" in changes:
        _check_category(session, actor, changes["category_id"])
    if "sku" in changes or "barcode" in changes:
        _check_codes(
            session, actor, changes.get("sku"), changes.get("barcode"), exclude_id=product.id
        )
    if "price_minor" in changes and changes["price_minor"] != product.price_minor:
        record_audit(
            session,
            tenant_id=actor.tenant_id,
            actor_user_id=actor.user_id,
            action="product.price_changed",
            entity_type="product",
            entity_id=product.id,
            details={"from": product.price_minor, "to": changes["price_minor"]},
        )
    for field, value in changes.items():
        setattr(product, field, value)
    try:
        with session.begin_nested():
            session.flush()
    except IntegrityError as exc:
        raise ConflictError("Another product already uses this SKU or barcode") from exc
    session.refresh(product)
    return product


def list_products(
    session: Session,
    actor: Actor,
    *,
    q: str | None,
    category_id: uuid.UUID | None,
    include_inactive: bool,
    cursor: str | None,
    limit: int,
) -> tuple[list[Product], str | None]:
    return repo.list_products(
        session,
        actor.tenant_id,
        q=q,
        category_id=category_id,
        include_inactive=include_inactive,
        cursor=cursor,
        limit=limit,
    )


def search_products(session: Session, actor: Actor, q: str, limit: int) -> list[Product]:
    return repo.search_products(session, actor.tenant_id, q, limit)


def lookup_by_code(session: Session, actor: Actor, code: str) -> Product:
    product = repo.find_by_code(session, actor.tenant_id, code.strip())
    if product is None:
        raise NotFoundError("No active product with this barcode or SKU")
    return product


def category_names(session: Session, actor: Actor) -> dict[uuid.UUID, str]:
    return repo.category_names(session, actor.tenant_id)


def products_by_ids(
    session: Session, tenant_id: uuid.UUID, ids: Sequence[uuid.UUID], *, for_update: bool = False
) -> dict[uuid.UUID, Product]:
    return repo.get_products(session, tenant_id, ids, for_update=for_update)


# --- Categories -----------------------------------------------------------------------------


def list_categories(session: Session, actor: Actor) -> list[CategoryOut]:
    return [
        CategoryOut(id=c.id, name=c.name, product_count=n)
        for c, n in repo.list_categories(session, actor.tenant_id)
    ]


def create_category(session: Session, actor: Actor, data: CategoryIn) -> CategoryOut:
    name = data.name.strip()
    if repo.get_category_by_name(session, actor.tenant_id, name):
        raise ConflictError("A category with this name already exists")
    category = Category(tenant_id=actor.tenant_id, name=name)
    session.add(category)
    session.flush()
    return CategoryOut(id=category.id, name=category.name)


def get_or_create_category(session: Session, tenant_id: uuid.UUID, name: str) -> Category:
    existing = repo.get_category_by_name(session, tenant_id, name)
    if existing:
        return existing
    category = Category(tenant_id=tenant_id, name=name.strip())
    session.add(category)
    session.flush()
    return category


def rename_category(
    session: Session, actor: Actor, category_id: uuid.UUID, data: CategoryIn
) -> CategoryOut:
    category = repo.get_category(session, actor.tenant_id, category_id)
    if category is None:
        raise NotFoundError("Category not found")
    other = repo.get_category_by_name(session, actor.tenant_id, data.name)
    if other and other.id != category.id:
        raise ConflictError("A category with this name already exists")
    category.name = data.name.strip()
    session.flush()
    return CategoryOut(id=category.id, name=category.name)


def delete_category(session: Session, actor: Actor, category_id: uuid.UUID) -> None:
    category = repo.get_category(session, actor.tenant_id, category_id)
    if category is None:
        raise NotFoundError("Category not found")
    session.delete(category)  # products keep existing with category_id = NULL (FK SET NULL)
    session.flush()
