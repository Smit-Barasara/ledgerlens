import uuid
from datetime import date
from functools import lru_cache

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.queue import CeleryQueueAdapter, QueueAdapter
from app.adapters.storage import StorageAdapter, build_storage_adapter
from app.auth.dependencies import get_current_user, require_csrf, require_role
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.ratelimit import RateLimiter, get_rate_limiter
from app.documents import service
from app.documents.schemas import (
    DocumentDetailResponse,
    DocumentListResponse,
    FileUrlResponse,
    UploadDocumentResponse,
)
from app.models import User

router = APIRouter(prefix="/documents", tags=["documents"])


@lru_cache(maxsize=1)
def _cached_storage() -> StorageAdapter:
    return build_storage_adapter(get_settings())


@lru_cache(maxsize=1)
def _cached_queue() -> QueueAdapter:
    return CeleryQueueAdapter()


def get_storage_adapter() -> StorageAdapter:
    return _cached_storage()


def get_queue_adapter() -> QueueAdapter:
    return _cached_queue()


@router.post(
    "",
    response_model=UploadDocumentResponse,
    dependencies=[Depends(require_csrf)],
)
async def upload_document(
    file: UploadFile = File(...),
    actor: User = Depends(require_role("admin", "reviewer")),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    storage: StorageAdapter = Depends(get_storage_adapter),
    queue: QueueAdapter = Depends(get_queue_adapter),
    limiter: RateLimiter = Depends(get_rate_limiter),
) -> JSONResponse:
    await limiter.check(f"upload:{actor.id}", limit=30, window_seconds=60)
    data = await file.read()
    doc, duplicate = await service.upload_document(
        session,
        actor=actor,
        filename=file.filename,
        data=data,
        settings=settings,
        storage=storage,
        queue=queue,
    )
    payload = UploadDocumentResponse(id=doc.id, status=doc.status, duplicate=duplicate)
    return JSONResponse(
        status_code=status.HTTP_200_OK if duplicate else status.HTTP_202_ACCEPTED,
        content=payload.model_dump(mode="json"),
    )


@router.get("", response_model=DocumentListResponse)
async def list_documents(
    doc_status: str | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None),
    date_from: date | None = Query(default=None, alias="from"),
    date_to: date | None = Query(default=None, alias="to"),
    limit: int = Query(default=25, ge=1, le=100),
    cursor: str | None = Query(default=None),
    actor: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> DocumentListResponse:
    items, next_cursor = await service.list_documents(
        session,
        actor=actor,
        status=doc_status,
        q=q,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        cursor=cursor,
    )
    return DocumentListResponse(items=items, next_cursor=next_cursor)


@router.get("/{document_id}", response_model=DocumentDetailResponse)
async def get_document(
    document_id: uuid.UUID,
    actor: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> DocumentDetailResponse:
    return await service.get_document_detail(session, org_id=actor.org_id, document_id=document_id)


@router.get("/{document_id}/file", response_model=FileUrlResponse)
async def get_document_file(
    document_id: uuid.UUID,
    actor: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
    storage: StorageAdapter = Depends(get_storage_adapter),
) -> FileUrlResponse:
    signed = await service.get_file_url(
        session, actor=actor, document_id=document_id, storage=storage
    )
    return FileUrlResponse(url=signed.url, expires_at=signed.expires_at)


@router.get("/{document_id}/file/content")
async def get_document_file_content(
    document_id: uuid.UUID,
    token: str = Query(...),
    actor: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    storage: StorageAdapter = Depends(get_storage_adapter),
) -> Response:
    data, mime_type, filename = await service.read_local_file_content(
        session,
        actor=actor,
        document_id=document_id,
        token=token,
        settings=settings,
        storage=storage,
    )
    return Response(
        content=data,
        media_type=mime_type,
        headers={
            "Content-Disposition": f'inline; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post(
    "/{document_id}/retry",
    response_model=UploadDocumentResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_csrf)],
)
async def retry_document(
    document_id: uuid.UUID,
    actor: User = Depends(require_role("admin", "reviewer")),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    queue: QueueAdapter = Depends(get_queue_adapter),
) -> UploadDocumentResponse:
    doc = await service.retry_document(
        session, actor=actor, document_id=document_id, settings=settings, queue=queue
    )
    return UploadDocumentResponse(id=doc.id, status=doc.status, duplicate=False)


@router.delete(
    "/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf)],
)
async def delete_document(
    document_id: uuid.UUID,
    actor: User = Depends(require_role("admin")),
    session: AsyncSession = Depends(get_db),
    storage: StorageAdapter = Depends(get_storage_adapter),
) -> None:
    await service.delete_document(session, actor=actor, document_id=document_id, storage=storage)
