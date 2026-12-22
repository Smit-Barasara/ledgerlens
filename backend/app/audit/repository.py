from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditEvent


async def insert_audit_event(session: AsyncSession, event: AuditEvent) -> AuditEvent:
    session.add(event)
    await session.flush()
    return event
