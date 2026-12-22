import uuid
from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import and_, desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_role
from app.core.db import get_db, set_tenant_context
from app.core.errors import AppError, ErrorCode
from app.models import AuditEvent, User

router = APIRouter(prefix="/audit", tags=["audit"])


class AuditEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    actor_id: uuid.UUID | None = None
    entity_type: str
    entity_id: uuid.UUID
    action: str
    changes: dict[str, Any]
    created_at: datetime


class AuditListResponse(BaseModel):
    items: list[AuditEventResponse]
    next_cursor: str | None = None


@router.get("", response_model=AuditListResponse)
async def list_audit_events(
    entity_id: uuid.UUID | None = Query(default=None),
    date_from: date | None = Query(default=None, alias="from"),
    date_to: date | None = Query(default=None, alias="to"),
    limit: int = Query(default=25, ge=1, le=100),
    cursor: str | None = Query(default=None),
    actor: User = Depends(require_role("admin")),
    session: AsyncSession = Depends(get_db),
) -> AuditListResponse:
    await set_tenant_context(session, actor.org_id)
    stmt = select(AuditEvent).where(AuditEvent.org_id == actor.org_id)
    if entity_id is not None:
        stmt = stmt.where(AuditEvent.entity_id == entity_id)
    if date_from is not None:
        stmt = stmt.where(func.date(AuditEvent.created_at) >= date_from)
    if date_to is not None:
        stmt = stmt.where(func.date(AuditEvent.created_at) <= date_to)
    if cursor:
        try:
            ts_str, id_str = cursor.split("|", 1)
            c_ts, c_id = datetime.fromisoformat(ts_str), uuid.UUID(id_str)
        except ValueError as exc:
            raise AppError(ErrorCode.VALIDATION_FAILED, "Invalid cursor value.") from exc
        stmt = stmt.where(
            or_(
                AuditEvent.created_at < c_ts,
                and_(AuditEvent.created_at == c_ts, AuditEvent.id < c_id),
            )
        )

    stmt = stmt.order_by(desc(AuditEvent.created_at), desc(AuditEvent.id)).limit(limit + 1)
    rows = list((await session.execute(stmt)).scalars().all())
    has_more = len(rows) > limit
    page = rows[:limit]
    next_cursor = f"{page[-1].created_at.isoformat()}|{page[-1].id}" if has_more and page else None
    return AuditListResponse(
        items=[AuditEventResponse.model_validate(r) for r in page],
        next_cursor=next_cursor,
    )
