from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_csrf, require_role
from app.core.db import get_db
from app.core.ratelimit import RateLimiter, get_rate_limiter
from app.export import service
from app.models import User

router = APIRouter(prefix="/exports", tags=["exports"])


class ExportRequest(BaseModel):
    format: Literal["csv", "xlsx"] = "csv"
    date_from: date | None = None
    date_to: date | None = None
    supplier_gstin: str | None = None


@router.post("", dependencies=[Depends(require_csrf)])
async def create_export(
    payload: ExportRequest,
    actor: User = Depends(require_role("admin", "reviewer")),
    session: AsyncSession = Depends(get_db),
    limiter: RateLimiter = Depends(get_rate_limiter),
) -> Response:
    await limiter.check(f"export:{actor.id}", limit=5, window_seconds=60)
    data, media_type, filename, count = await service.generate_export(
        session,
        actor=actor,
        export_format=payload.format,
        date_from=payload.date_from,
        date_to=payload.date_to,
        supplier_gstin=payload.supplier_gstin,
    )
    return Response(
        content=data,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Export-Row-Count": str(count),
            "X-Content-Type-Options": "nosniff",
        },
    )
