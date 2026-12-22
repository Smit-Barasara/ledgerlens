import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_csrf, require_role
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.documents.schemas import DocumentDetailResponse
from app.models import User
from app.review import service
from app.review.schemas import ApproveRequest, EditFieldsRequest, RejectRequest

router = APIRouter(prefix="/documents", tags=["review"])


@router.patch(
    "/{document_id}/fields",
    response_model=DocumentDetailResponse,
    dependencies=[Depends(require_csrf)],
)
async def edit_fields(
    document_id: uuid.UUID,
    payload: EditFieldsRequest,
    actor: User = Depends(require_role("admin", "reviewer")),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> DocumentDetailResponse:
    return await service.edit_document_fields(
        session,
        actor=actor,
        document_id=document_id,
        version=payload.version,
        changes=payload.changes,
        settings=settings,
    )


@router.post(
    "/{document_id}/approve",
    response_model=DocumentDetailResponse,
    dependencies=[Depends(require_csrf)],
)
async def approve(
    document_id: uuid.UUID,
    payload: ApproveRequest,
    actor: User = Depends(require_role("admin", "reviewer")),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> DocumentDetailResponse:
    return await service.approve_document(
        session,
        actor=actor,
        document_id=document_id,
        version=payload.version,
        override_reason=payload.override_reason,
        settings=settings,
    )


@router.post(
    "/{document_id}/reject",
    response_model=DocumentDetailResponse,
    dependencies=[Depends(require_csrf)],
)
async def reject(
    document_id: uuid.UUID,
    payload: RejectRequest,
    actor: User = Depends(require_role("admin", "reviewer")),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> DocumentDetailResponse:
    return await service.reject_document(
        session,
        actor=actor,
        document_id=document_id,
        version=payload.version,
        reason=payload.reason,
        settings=settings,
    )
