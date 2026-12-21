from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.deps import DbSession, IdP, authorize
from app.core.security.permissions import Permission
from app.core.security.principal import Actor
from app.domains.users import services
from app.domains.users.schemas import MemberCreate, MemberOut, MemberUpdate

router = APIRouter(prefix="/users", tags=["users"])

CanRead = Annotated[Actor, Depends(authorize(Permission.USERS_READ))]
CanWrite = Annotated[Actor, Depends(authorize(Permission.USERS_WRITE))]


@router.get("", response_model=list[MemberOut], summary="Team members of this business")
def list_members(db: DbSession, actor: CanRead) -> list[MemberOut]:
    return services.list_members(db, actor)


@router.post("", response_model=MemberOut, status_code=status.HTTP_201_CREATED)
def add_member(db: DbSession, actor: CanWrite, idp: IdP, body: MemberCreate) -> MemberOut:
    return services.add_member(db, actor, idp, body)


@router.patch("/{membership_id}", response_model=MemberOut)
def update_member(
    db: DbSession, actor: CanWrite, membership_id: uuid.UUID, body: MemberUpdate
) -> MemberOut:
    return services.update_member(db, actor, membership_id, body)
