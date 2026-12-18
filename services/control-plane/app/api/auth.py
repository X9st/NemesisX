"""Authentication endpoints: register, login and current user."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request, status

from app.api.deps import CurrentUser, DbSession
from app.core.config import get_settings
from app.core.envelope import envelope
from app.core.errors import ForbiddenError
from app.core.request_context import get_request_id
from app.core.security import create_access_token
from app.domain.schemas import (
    Envelope,
    LoginRequest,
    RegisterRequest,
    TokenResponse,
    UserOut,
)
from app.domain.services import auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


def _token_response(user: Any) -> dict[str, Any]:
    token, expires_in = create_access_token(user.id, user.email)
    body = TokenResponse(
        access_token=token,
        expires_in=expires_in,
        user=UserOut.model_validate(user),
    )
    return body.model_dump(mode="json")


@router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    responses={201: {"model": Envelope[TokenResponse]}},
)
async def register(
    payload: RegisterRequest, request: Request, session: DbSession
) -> dict[str, Any]:
    if not get_settings().allow_registration:
        raise ForbiddenError("Self-registration is disabled")
    user = await auth_service.register_user(
        session,
        email=str(payload.email),
        password=payload.password,
        display_name=payload.display_name,
    )
    return envelope(_token_response(user), get_request_id(request))


@router.post("/login", responses={200: {"model": Envelope[TokenResponse]}})
async def login(
    payload: LoginRequest, request: Request, session: DbSession
) -> dict[str, Any]:
    user = await auth_service.authenticate_user(
        session, email=str(payload.email), password=payload.password
    )
    return envelope(_token_response(user), get_request_id(request))


@router.get("/me", responses={200: {"model": Envelope[UserOut]}})
async def me(request: Request, current_user: CurrentUser) -> dict[str, Any]:
    return envelope(
        UserOut.model_validate(current_user).model_dump(mode="json"),
        get_request_id(request),
    )
