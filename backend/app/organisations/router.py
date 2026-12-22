import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.email import EmailAdapter
from app.auth.dependencies import get_email_adapter, require_csrf, require_role
from app.auth.schemas import OrganisationResponse, UserResponse
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.models import User
from app.organisations import service
from app.organisations.schemas import (
    InviteAcceptRequest,
    InviteCreateRequest,
    InviteResponse,
    OrganisationUpdateRequest,
    UserListResponse,
    UserUpdateRequest,
)

router = APIRouter(tags=["organisations"])


@router.post(
    "/users/invites",
    response_model=InviteResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
async def create_invite(
    payload: InviteCreateRequest,
    actor: User = Depends(require_role("admin")),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    email_adapter: EmailAdapter = Depends(get_email_adapter),
) -> InviteResponse:
    invite = await service.create_invite(
        session,
        actor=actor,
        email=payload.email,
        role=payload.role,
        settings=settings,
        email_adapter=email_adapter,
    )
    return InviteResponse.model_validate(invite)


@router.post(
    "/invites/accept",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
async def accept_invite(
    payload: InviteAcceptRequest,
    session: AsyncSession = Depends(get_db),
) -> UserResponse:
    user = await service.accept_invite(
        session,
        raw_token=payload.token,
        name=payload.name,
        password=payload.password,
    )
    return UserResponse.model_validate(user)


@router.get("/users", response_model=UserListResponse)
async def list_users(
    limit: int = Query(default=25, ge=1, le=100),
    cursor: str | None = Query(default=None),
    actor: User = Depends(require_role("admin")),
    session: AsyncSession = Depends(get_db),
) -> UserListResponse:
    items, next_cursor = await service.list_users(session, actor=actor, limit=limit, cursor=cursor)
    return UserListResponse(
        items=[UserResponse.model_validate(u) for u in items],
        next_cursor=next_cursor,
    )


@router.patch(
    "/users/{user_id}",
    response_model=UserResponse,
    dependencies=[Depends(require_csrf)],
)
async def update_user(
    user_id: uuid.UUID,
    payload: UserUpdateRequest,
    actor: User = Depends(require_role("admin")),
    session: AsyncSession = Depends(get_db),
) -> UserResponse:
    user = await service.update_user(
        session,
        actor=actor,
        target_user_id=user_id,
        role=payload.role,
        active=payload.active,
    )
    return UserResponse.model_validate(user)


@router.patch(
    "/organisation",
    response_model=OrganisationResponse,
    dependencies=[Depends(require_csrf)],
)
async def update_organisation(
    payload: OrganisationUpdateRequest,
    actor: User = Depends(require_role("admin")),
    session: AsyncSession = Depends(get_db),
) -> OrganisationResponse:
    org = await service.update_organisation(
        session,
        actor=actor,
        name=payload.name,
        gstin=payload.gstin,
    )
    return OrganisationResponse.model_validate(org)
