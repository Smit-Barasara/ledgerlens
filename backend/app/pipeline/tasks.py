"""Celery tasks and beat schedule."""

import uuid

from celery import Celery

from app.adapters.queue import CeleryQueueAdapter
from app.adapters.storage import build_storage_adapter
from app.core.config import get_settings
from app.core.db import get_sync_system_sessionmaker, sync_app_session
from app.core.logging import (
    configure_logging,
    document_id_log_var,
    org_id_log_var,
    request_id_var,
    task_id_log_var,
)
from app.pipeline.budget import RedisBudgetController
from app.pipeline.extractor import build_extractor
from app.pipeline.ocr import FakeOcrEngine, OcrEngine, PaddleOcrEngine, VisionOcrEngine
from app.pipeline.orchestrator import run_processing_pipeline
from app.pipeline.sweeper import purge_expired_files, sweep_stuck_documents

settings = get_settings()

celery_app = Celery(
    "ledgerlens",
    broker=settings.redis_url,
    backend=settings.redis_url,
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_time_limit=240,
    task_soft_time_limit=210,
    beat_schedule={
        "sweep-stuck-documents": {
            "task": "pipeline.sweep",
            "schedule": 60.0,
        },
        "purge-expired-files": {
            "task": "pipeline.purge_expired",
            "schedule": 86400.0,
        },
    },
)


@celery_app.task(name="pipeline.ping")  # type: ignore[untyped-decorator]
def ping() -> str:
    return "pong"


@celery_app.task(name="pipeline.process_document", bind=True)  # type: ignore[untyped-decorator]
def process_document(
    self: object, document_id: str, org_id: str, request_id: str | None = None
) -> str | None:
    configure_logging()
    cfg = get_settings()
    req_tok = request_id_var.set(request_id)
    org_tok = org_id_log_var.set(org_id)
    doc_tok = document_id_log_var.set(document_id)
    task_tok = task_id_log_var.set(getattr(getattr(self, "request", None), "id", None))
    budget = RedisBudgetController(cfg.redis_url, cfg.daily_model_budget_usd)
    try:
        storage = build_storage_adapter(cfg)
        extractor = build_extractor(cfg)
        ocr_engine: OcrEngine
        if cfg.extractor == "fake":
            ocr_engine = FakeOcrEngine()
        elif cfg.extractor == "groq":
            ocr_engine = VisionOcrEngine()
        else:
            ocr_engine = PaddleOcrEngine()
        doc_uuid = uuid.UUID(document_id)
        org_uuid = uuid.UUID(org_id)
        with sync_app_session(org_uuid) as session:
            return run_processing_pipeline(
                session,
                org_id=org_uuid,
                document_id=doc_uuid,
                settings=cfg,
                storage=storage,
                extractor=extractor,
                ocr_engine=ocr_engine,
                budget=budget,
            )
    finally:
        budget.close()
        task_id_log_var.reset(task_tok)
        document_id_log_var.reset(doc_tok)
        org_id_log_var.reset(org_tok)
        request_id_var.reset(req_tok)


@celery_app.task(name="pipeline.sweep")  # type: ignore[untyped-decorator]
def sweep_task() -> int:
    configure_logging()
    factory = get_sync_system_sessionmaker()
    with factory() as session:
        return sweep_stuck_documents(session, queue=CeleryQueueAdapter())


@celery_app.task(name="pipeline.purge_expired")  # type: ignore[untyped-decorator]
def purge_expired_task() -> int:
    configure_logging()
    cfg = get_settings()
    storage = build_storage_adapter(cfg)
    factory = get_sync_system_sessionmaker()
    with factory() as session:
        return purge_expired_files(session, storage=storage)
