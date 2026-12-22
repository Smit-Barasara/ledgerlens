from collections import Counter
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import set_tenant_context
from app.models import AuditEvent, Document, ExtractionAttempt, User


async def get_metrics_summary(
    session: AsyncSession,
    *,
    actor: User,
    date_from: date | None = None,
    date_to: date | None = None,
) -> dict[str, Any]:
    await set_tenant_context(session, actor.org_id)

    doc_stmt = select(Document.status, func.count(Document.id)).where(
        Document.org_id == actor.org_id, Document.deleted_at.is_(None)
    )
    if date_from is not None:
        doc_stmt = doc_stmt.where(func.date(Document.created_at) >= date_from)
    if date_to is not None:
        doc_stmt = doc_stmt.where(func.date(Document.created_at) <= date_to)
    doc_stmt = doc_stmt.group_by(Document.status)
    status_counts = {
        str(status): int(cnt) for status, cnt in (await session.execute(doc_stmt)).all()
    }
    total_docs = sum(status_counts.values())
    review_count = status_counts.get("NEEDS_REVIEW", 0)
    review_rate = (review_count / total_docs) if total_docs else 0.0

    # Latency p95 and total LLM cost from extraction_attempts.
    att_stmt = select(ExtractionAttempt.latency_ms, ExtractionAttempt.cost_usd).where(
        ExtractionAttempt.org_id == actor.org_id
    )
    if date_from is not None:
        att_stmt = att_stmt.where(func.date(ExtractionAttempt.created_at) >= date_from)
    if date_to is not None:
        att_stmt = att_stmt.where(func.date(ExtractionAttempt.created_at) <= date_to)
    att_rows = (await session.execute(att_stmt)).all()
    latencies = sorted(int(r[0]) for r in att_rows if r[0] is not None)
    p95_ms = (
        latencies[min(len(latencies) - 1, int(0.95 * (len(latencies) - 1)))] if latencies else 0
    )
    total_cost = sum((Decimal(r[1] or 0) for r in att_rows), Decimal("0"))

    # Top corrected fields from document.edited audit events.
    edit_stmt = select(AuditEvent.changes).where(
        AuditEvent.org_id == actor.org_id, AuditEvent.action == "document.edited"
    )
    if date_from is not None:
        edit_stmt = edit_stmt.where(func.date(AuditEvent.created_at) >= date_from)
    if date_to is not None:
        edit_stmt = edit_stmt.where(func.date(AuditEvent.created_at) <= date_to)
    field_counter: Counter[str] = Counter()
    for (changes,) in (await session.execute(edit_stmt)).all():
        if isinstance(changes, dict):
            for key in changes:
                field_counter[str(key)] += 1

    return {
        "total_documents": total_docs,
        "status_counts": status_counts,
        "review_rate": round(review_rate, 4),
        "p95_latency_ms": p95_ms,
        "total_cost_usd": f"{total_cost:.6f}",
        "top_corrected_fields": [
            {"field": field, "count": count} for field, count in field_counter.most_common(10)
        ],
    }
