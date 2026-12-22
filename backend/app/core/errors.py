from enum import StrEnum
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException


class ErrorCode(StrEnum):
    VALIDATION_FAILED = "VALIDATION_FAILED"
    INVALID_FILE_TYPE = "INVALID_FILE_TYPE"
    FILE_ENCRYPTED = "FILE_ENCRYPTED"
    TOO_MANY_PAGES = "TOO_MANY_PAGES"
    FILE_TOO_LARGE = "FILE_TOO_LARGE"
    EXPORT_TOO_LARGE = "EXPORT_TOO_LARGE"
    UNAUTHENTICATED = "UNAUTHENTICATED"
    INVALID_CREDENTIALS = "INVALID_CREDENTIALS"
    FORBIDDEN = "FORBIDDEN"
    CSRF_FAILED = "CSRF_FAILED"
    NOT_FOUND = "NOT_FOUND"
    VERSION_CONFLICT = "VERSION_CONFLICT"
    INVALID_STATE = "INVALID_STATE"
    UNRESOLVED_ERRORS = "UNRESOLVED_ERRORS"
    EMAIL_TAKEN = "EMAIL_TAKEN"
    LAST_ADMIN = "LAST_ADMIN"
    RATE_LIMITED = "RATE_LIMITED"
    DAILY_LIMIT_REACHED = "DAILY_LIMIT_REACHED"
    INTERNAL = "INTERNAL"


ERROR_STATUS_MAP: dict[ErrorCode, int] = {
    ErrorCode.VALIDATION_FAILED: 422,
    ErrorCode.INVALID_FILE_TYPE: 422,
    ErrorCode.FILE_ENCRYPTED: 422,
    ErrorCode.TOO_MANY_PAGES: 422,
    ErrorCode.FILE_TOO_LARGE: 413,
    ErrorCode.EXPORT_TOO_LARGE: 413,
    ErrorCode.UNAUTHENTICATED: 401,
    ErrorCode.INVALID_CREDENTIALS: 401,
    ErrorCode.FORBIDDEN: 403,
    ErrorCode.CSRF_FAILED: 403,
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.VERSION_CONFLICT: 409,
    ErrorCode.INVALID_STATE: 409,
    ErrorCode.UNRESOLVED_ERRORS: 409,
    ErrorCode.EMAIL_TAKEN: 409,
    ErrorCode.LAST_ADMIN: 409,
    ErrorCode.RATE_LIMITED: 429,
    ErrorCode.DAILY_LIMIT_REACHED: 429,
    ErrorCode.INTERNAL: 500,
}

PROBLEM_CONTENT_TYPE = "application/problem+json"


class ProblemDetails(BaseModel):
    type: str = "about:blank"
    title: str
    status: int
    detail: str
    instance: str
    code: ErrorCode
    errors: list[dict[str, Any]] | None = None


class AppError(Exception):
    """Domain/application error serialized as RFC 9457 Problem Details."""

    def __init__(
        self,
        code: ErrorCode,
        detail: str,
        *,
        status: int | None = None,
        title: str | None = None,
        errors: list[dict[str, Any]] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(detail)
        self.code = code
        self.status = status if status is not None else ERROR_STATUS_MAP[code]
        self.title = title if title is not None else HTTPStatus(self.status).phrase
        self.detail = detail
        self.errors = errors
        self.headers = headers


def _problem_response(
    request: Request,
    *,
    code: ErrorCode,
    status: int,
    detail: str,
    title: str | None = None,
    errors: list[dict[str, Any]] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    problem = ProblemDetails(
        type=f"urn:ledgerlens:error:{code.value.lower()}",
        title=title or HTTPStatus(status).phrase,
        status=status,
        detail=detail,
        instance=request.url.path,
        code=code,
        errors=errors,
    )
    return JSONResponse(
        status_code=status,
        content=problem.model_dump(exclude_none=True),
        media_type=PROBLEM_CONTENT_TYPE,
        headers=headers,
    )


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        return _problem_response(
            request,
            code=exc.code,
            status=exc.status,
            title=exc.title,
            detail=exc.detail,
            errors=exc.errors,
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        sanitized_errors = [
            {
                "loc": [str(part) for part in err.get("loc", ())],
                "msg": str(err.get("msg", "Invalid value")),
                "type": str(err.get("type", "value_error")),
            }
            for err in exc.errors()
        ]
        return _problem_response(
            request,
            code=ErrorCode.VALIDATION_FAILED,
            status=422,
            title="Validation Failed",
            detail="One or more fields failed validation.",
            errors=sanitized_errors,
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        status_to_code: dict[int, ErrorCode] = {
            401: ErrorCode.UNAUTHENTICATED,
            403: ErrorCode.FORBIDDEN,
            404: ErrorCode.NOT_FOUND,
            413: ErrorCode.FILE_TOO_LARGE,
            422: ErrorCode.VALIDATION_FAILED,
            429: ErrorCode.RATE_LIMITED,
        }
        code = status_to_code.get(exc.status_code, ErrorCode.INTERNAL)
        detail = exc.detail if isinstance(exc.detail, str) else HTTPStatus(exc.status_code).phrase
        return _problem_response(
            request,
            code=code,
            status=exc.status_code,
            detail=detail,
            headers=dict(exc.headers) if exc.headers else None,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        return _problem_response(
            request,
            code=ErrorCode.INTERNAL,
            status=500,
            title="Internal Server Error",
            detail="An unexpected error occurred.",
        )
