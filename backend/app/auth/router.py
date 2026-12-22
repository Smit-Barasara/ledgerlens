from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.email import EmailAdapter
from app.auth import service
from app.auth.dependencies import get_current_user, get_email_adapter, require_csrf
from app.auth.schemas import (
    CsrfResponse,
    LoginRequest,
    MeResponse,
    OrganisationResponse,
    PasswordResetConfirmRequest,
    PasswordResetRequest,
    RegisterRequest,
    UserResponse,
)
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.ratelimit import RateLimiter, get_rate_limiter
from app.core.security import (
    ACCESS_COOKIE_NAME,
    CSRF_COOKIE_NAME,
    REFRESH_COOKIE_NAME,
    REFRESH_COOKIE_PATH,
    generate_csrf_token,
)
from app.models import User

router = APIRouter(prefix="/auth", tags=["auth"])


def _set_auth_cookies(
    response: Response,
    *,
    access_token: str,
    refresh_token: str,
    settings: Settings,
) -> str:
    csrf_token = generate_csrf_token()
    response.set_cookie(
        key=ACCESS_COOKIE_NAME,
        value=access_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.access_token_minutes * 60,
        path="/",
    )
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.refresh_token_days * 86400,
        path=REFRESH_COOKIE_PATH,
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf_token,
        httponly=False,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.refresh_token_days * 86400,
        path="/",
    )
    return csrf_token


def _clear_auth_cookies(response: Response, *, settings: Settings) -> None:
    response.delete_cookie(key=ACCESS_COOKIE_NAME, path="/", secure=settings.cookie_secure)
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME, path=REFRESH_COOKIE_PATH, secure=settings.cookie_secure
    )
    response.delete_cookie(key=CSRF_COOKIE_NAME, path="/", secure=settings.cookie_secure)


@router.get("/csrf", response_model=CsrfResponse)
async def get_csrf(
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
) -> CsrfResponse:
    token = request.cookies.get(CSRF_COOKIE_NAME) or generate_csrf_token()
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=token,
        httponly=False,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.refresh_token_days * 86400,
        path="/",
    )
    return CsrfResponse(csrf_token=token)


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterRequest,
    session: AsyncSession = Depends(get_db),
) -> UserResponse:
    user = await service.register_organisation(
        session,
        organisation_name=payload.organisation_name,
        gstin=payload.gstin,
        name=payload.name,
        email=payload.email,
        password=payload.password,
    )
    return UserResponse.model_validate(user)


@router.post("/login", response_model=UserResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    limiter: RateLimiter = Depends(get_rate_limiter),
) -> UserResponse:
    client_ip = request.client.host if request.client else "unknown"
    await limiter.check(f"login:{client_ip}", limit=10, window_seconds=60)
    user, tokens = await service.login(
        session,
        email=payload.email,
        password=payload.password,
        settings=settings,
    )
    _set_auth_cookies(
        response,
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        settings=settings,
    )
    return UserResponse.model_validate(user)


@router.post("/refresh", response_model=UserResponse, dependencies=[Depends(require_csrf)])
async def refresh(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> UserResponse:
    raw_refresh = request.cookies.get(REFRESH_COOKIE_NAME)
    user, tokens = await service.rotate_refresh_token(
        session,
        raw_refresh_token=raw_refresh,
        settings=settings,
    )
    _set_auth_cookies(
        response,
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        settings=settings,
    )
    return UserResponse.model_validate(user)


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf)],
)
async def logout(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> None:
    await service.logout(session, raw_refresh_token=request.cookies.get(REFRESH_COOKIE_NAME))
    _clear_auth_cookies(response, settings=settings)


@router.get("/me", response_model=MeResponse)
async def me(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> MeResponse:
    user, org = await service.get_me(session, user=current_user)
    return MeResponse(
        user=UserResponse.model_validate(user),
        organisation=OrganisationResponse.model_validate(org),
    )


@router.post("/password-reset", status_code=status.HTTP_202_ACCEPTED)
async def password_reset(
    payload: PasswordResetRequest,
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    email_adapter: EmailAdapter = Depends(get_email_adapter),
) -> dict[str, str]:
    await service.request_password_reset(
        session,
        email=payload.email,
        settings=settings,
        email_adapter=email_adapter,
    )
    return {"status": "accepted"}


@router.post("/password-reset/confirm", status_code=status.HTTP_204_NO_CONTENT)
async def password_reset_confirm(
    payload: PasswordResetConfirmRequest,
    session: AsyncSession = Depends(get_db),
) -> None:
    await service.confirm_password_reset(
        session,
        raw_token=payload.token,
        new_password=payload.password,
    )
