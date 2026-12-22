import uuid
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class EnqueuedJob:
    document_id: uuid.UUID
    org_id: uuid.UUID
    request_id: str | None = None


class QueueAdapter(Protocol):
    def enqueue_document(
        self,
        *,
        document_id: uuid.UUID,
        org_id: uuid.UUID,
        request_id: str | None = None,
    ) -> None: ...


class CeleryQueueAdapter:
    def enqueue_document(
        self,
        *,
        document_id: uuid.UUID,
        org_id: uuid.UUID,
        request_id: str | None = None,
    ) -> None:
        from app.pipeline.tasks import process_document

        process_document.delay(str(document_id), str(org_id), request_id)


class FakeQueueAdapter:
    def __init__(self) -> None:
        self.enqueued: list[EnqueuedJob] = []
        self.fail_enqueue: Exception | None = None

    def enqueue_document(
        self,
        *,
        document_id: uuid.UUID,
        org_id: uuid.UUID,
        request_id: str | None = None,
    ) -> None:
        if self.fail_enqueue is not None:
            raise self.fail_enqueue
        self.enqueued.append(
            EnqueuedJob(document_id=document_id, org_id=org_id, request_id=request_id)
        )
