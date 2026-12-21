from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.errors import ModuleNotEnabledError, ValidationFailedError
from app.domains.entitlements.models import TenantModule
from app.domains.entitlements.modules import DEFAULT_MODULES, MODULES, ModuleKey


def enabled_modules(session: Session, tenant_id: uuid.UUID) -> set[ModuleKey]:
    rows = session.execute(
        select(TenantModule.module_key).where(
            TenantModule.tenant_id == tenant_id, TenantModule.enabled.is_(True)
        )
    ).scalars()
    return {ModuleKey(key) for key in rows if key in ModuleKey._value2member_map_}


def require_module(session: Session, tenant_id: uuid.UUID, module: ModuleKey) -> None:
    if module not in enabled_modules(session, tenant_id):
        raise ModuleNotEnabledError(f"The '{MODULES[module].name}' module is not enabled")


def seed_default_modules(session: Session, tenant_id: uuid.UUID) -> None:
    _upsert(session, tenant_id, dict.fromkeys(DEFAULT_MODULES, True))


def validate_module_set(enabled: Iterable[ModuleKey]) -> None:
    enabled_set = set(enabled)
    for key, definition in MODULES.items():
        if definition.core and key not in enabled_set:
            raise ValidationFailedError(f"'{definition.name}' is a core module")
        if key in enabled_set:
            missing = [d for d in definition.depends_on if d not in enabled_set]
            if missing:
                names = ", ".join(MODULES[d].name for d in missing)
                raise ValidationFailedError(f"'{definition.name}' requires: {names}")


def set_modules(
    session: Session, tenant_id: uuid.UUID, changes: Mapping[ModuleKey, bool]
) -> set[ModuleKey]:
    current = enabled_modules(session, tenant_id)
    target = {k for k in current if changes.get(k, True)} | {k for k, v in changes.items() if v}
    validate_module_set(target)
    _upsert(session, tenant_id, {key: key in target for key in MODULES})
    return target


def _upsert(session: Session, tenant_id: uuid.UUID, values: Mapping[ModuleKey, bool]) -> None:
    for key, enabled in values.items():
        session.execute(
            insert(TenantModule)
            .values(tenant_id=tenant_id, module_key=key.value, enabled=enabled)
            .on_conflict_do_update(
                index_elements=["tenant_id", "module_key"], set_={"enabled": enabled}
            )
        )
