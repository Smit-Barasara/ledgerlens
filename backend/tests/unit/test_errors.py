import httpx
from fastapi import FastAPI

from app.core.errors import PROBLEM_CONTENT_TYPE, AppError, ErrorCode, register_error_handlers


async def test_rfc9457_app_error_response() -> None:
    app = FastAPI()
    register_error_handlers(app)

    @app.get("/boom")
    async def boom() -> None:
        raise AppError(ErrorCode.LAST_ADMIN, "Cannot demote the last active admin.")

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/boom")

    assert resp.status_code == 409
    assert resp.headers["content-type"] == PROBLEM_CONTENT_TYPE
    body = resp.json()
    assert body["code"] == "LAST_ADMIN"
    assert body["status"] == 409
    assert body["instance"] == "/boom"
    assert "last active admin" in body["detail"]
    assert body["type"] == "urn:ledgerlens:error:last_admin"


async def test_rfc9457_validation_error_response() -> None:
    app = FastAPI()
    register_error_handlers(app)

    @app.get("/items/{item_id}")
    async def get_item(item_id: int) -> dict[str, int]:
        return {"id": item_id}

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/items/not-an-int")

    assert resp.status_code == 422
    assert resp.headers["content-type"] == PROBLEM_CONTENT_TYPE
    body = resp.json()
    assert body["code"] == "VALIDATION_FAILED"
    assert isinstance(body["errors"], list)
    assert len(body["errors"]) == 1
