import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.repository import insert_audit_event
from app.models import AuditEvent


async def record_audit_event(
    session: AsyncSession,
    *,
    org_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    entity_type: str,
    entity_id: uuid.UUID,
    action: str,
    changes: dict[str, Any] | None = None,
) -> AuditEvent:
    event = AuditEvent(
        org_id=org_id,
        actor_id=actor_id,
        entity_type=entity_type,
        entity_id=entity_id,
        action=action,
        changes=changes or {},
    )
    return await insert_audit_event(session, event)
