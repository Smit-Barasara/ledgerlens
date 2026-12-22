import json
import uuid
from collections.abc import AsyncIterator

import redis
import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from app.auth.dependencies import get_current_user
from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.models import User

logger = get_logger(__name__)

router = APIRouter(tags=["events"])


def org_events_channel(org_id: uuid.UUID | str) -> str:
    return f"events:org:{org_id}"


def publish_document_status(
    *,
    redis_url: str,
    org_id: uuid.UUID | str,
    document_id: uuid.UUID | str,
    status: str,
) -> None:
    """Publish a document status update AFTER database commit (best-effort)."""
    payload = json.dumps(
        {
            "type": "document.status",
            "document_id": str(document_id),
            "status": status,
        }
    )
    try:
        client = redis.from_url(redis_url, socket_connect_timeout=2, socket_timeout=2)
        try:
            client.publish(org_events_channel(org_id), payload)
        finally:
            client.close()
    except Exception:
        logger.warning("events.publish_failed", document_id=str(document_id), status=status)


@router.get("/events")
async def stream_events(
    request: Request,
    current_user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> StreamingResponse:
    channel_name = org_events_channel(current_user.org_id)

    async def event_generator() -> AsyncIterator[str]:
        client = aioredis.from_url(settings.redis_url)
        pubsub = client.pubsub()
        await pubsub.subscribe(channel_name)
        try:
            yield ": connected\n\n"
            while True:
                if await request.is_disconnected():
                    break
                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=15.0)
                if msg and msg.get("type") == "message":
                    raw = msg.get("data")
                    text_data = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
                    yield f"data: {text_data}\n\n"
                else:
                    yield ": keepalive\n\n"
        finally:
            await pubsub.unsubscribe(channel_name)
            await pubsub.close()
            await client.close()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
