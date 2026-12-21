from __future__ import annotations

import io
import uuid

import pytest
from PIL import Image

from app.core.errors import ValidationFailedError
from app.core.storage import assert_tenant_key, tenant_key
from app.domains.catalog.services import thumbnail_key_for
from app.domains.entitlements.modules import ModuleKey
from app.domains.entitlements.services import validate_module_set
from app.domains.imports_exports.processing import (
    ImportFileError,
    _safe_text,
    parse_row,
    read_csv,
)
from app.domains.sales.services import format_receipt_number
from lambdas.image_resize.handler import make_thumbnail


def test_module_dependencies_enforced() -> None:
    validate_module_set(set(ModuleKey))
    with pytest.raises(ValidationFailedError, match="requires"):
        validate_module_set({ModuleKey.CATALOG, ModuleKey.POS})
    with pytest.raises(ValidationFailedError, match="core"):
        validate_module_set({ModuleKey.SALES})


def test_receipt_number_format() -> None:
    assert format_receipt_number(1, 123) == "R1-000123"


def test_tenant_key_guard() -> None:
    tenant = uuid.uuid4()
    other = uuid.uuid4()
    key = tenant_key(tenant, "products", "p1", "original", "x.png")
    assert_tenant_key(tenant, key, "products", "p1", "original")
    with pytest.raises(ValidationFailedError):
        assert_tenant_key(other, key, "products", "p1", "original")
    with pytest.raises(ValidationFailedError):
        assert_tenant_key(tenant, key + "/../../x", "products", "p1", "original")


def test_thumbnail_key() -> None:
    assert (
        thumbnail_key_for("tenants/t/products/p/original/abc.png")
        == "tenants/t/products/p/thumb/abc.webp"
    )


def test_parse_row_valid_and_invalid() -> None:
    row = parse_row(
        2,
        {"name": " Cable ", "price": "450.5", "quantity": "3", "active": "no", "sku": ""},
        "PKR",
    )
    assert (row.name, row.price_minor, row.quantity, row.is_active, row.sku) == (
        "Cable",
        45050,
        3,
        False,
        None,
    )
    for bad in (
        {"price": "1"},
        {"name": "x"},
        {"name": "x", "price": "1.001"},
        {"name": "x", "price": "1", "quantity": "-2"},
    ):
        with pytest.raises(ValueError):  # noqa: PT011
            parse_row(2, bad, "PKR")


def test_read_csv_header_checks() -> None:
    rows = read_csv(b"\xef\xbb\xbfName, Price\nA,1\n", 10)
    assert rows == [{"name": "A", "price": "1"}]
    with pytest.raises(ImportFileError, match="Missing"):
        read_csv(b"title,cost\nA,1\n", 10)
    with pytest.raises(ImportFileError, match="more than"):
        read_csv(b"name,price\nA,1\nB,2\n", 1)


def test_spreadsheet_formula_injection_neutralised() -> None:
    assert _safe_text("=HYPERLINK(1)") == "'=HYPERLINK(1)"
    assert _safe_text("Cable") == "Cable"


def test_make_thumbnail() -> None:
    buffer = io.BytesIO()
    Image.new("RGB", (1000, 500), "red").save(buffer, format="PNG")
    thumb = Image.open(io.BytesIO(make_thumbnail(buffer.getvalue())))
    assert thumb.format == "WEBP"
    assert max(thumb.size) == 320
