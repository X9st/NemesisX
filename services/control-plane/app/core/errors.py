"""RFC 9457 Problem Details errors and FastAPI exception handlers."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.request_context import get_request_id

PROBLEM_BASE_URI = "https://nemesisx.dev/problems"
PROBLEM_MEDIA_TYPE = "application/problem+json"
logger = logging.getLogger(__name__)

_STATUS_CODES: dict[int, tuple[str, str]] = {
    400: ("Bad Request", "bad_request"),
    401: ("Unauthorized", "unauthorized"),
    403: ("Forbidden", "forbidden"),
    404: ("Not Found", "not_found"),
    405: ("Method Not Allowed", "method_not_allowed"),
    409: ("Conflict", "conflict"),
    422: ("Unprocessable Content", "validation_error"),
    502: ("Bad Gateway", "bad_gateway"),
    503: ("Service Unavailable", "service_unavailable"),
    504: ("Gateway Timeout", "gateway_timeout"),
    500: ("Internal Server Error", "internal_error"),
}


class AppError(Exception):
    """Base class for expected application errors rendered as Problem Details."""

    status_code: int = 500
    title: str = "Internal Server Error"
    code: str = "internal_error"
    headers: dict[str, str] | None = None

    def __init__(
        self,
        detail: str,
        *,
        extensions: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(detail)
        self.detail = detail
        self.extensions = extensions or {}
        if headers is not None:
            self.headers = headers


class BadRequestError(AppError):
    status_code = 400
    title = "Bad Request"
    code = "bad_request"


class UnauthorizedError(AppError):
    status_code = 401
    title = "Unauthorized"
    code = "unauthorized"
    headers = {"WWW-Authenticate": "Bearer"}


class ForbiddenError(AppError):
    status_code = 403
    title = "Forbidden"
    code = "forbidden"


class NotFoundError(AppError):
    status_code = 404
    title = "Not Found"
    code = "not_found"


class ConflictError(AppError):
    status_code = 409
    title = "Conflict"
    code = "conflict"


class UnprocessableError(AppError):
    status_code = 422
    title = "Unprocessable Content"
    code = "unprocessable"


class BadGatewayError(AppError):
    status_code = 502
    title = "Bad Gateway"
    code = "bad_gateway"


class ServiceUnavailableError(AppError):
    status_code = 503
    title = "Service Unavailable"
    code = "service_unavailable"


class GatewayTimeoutError(AppError):
    status_code = 504
    title = "Gateway Timeout"
    code = "gateway_timeout"


def problem_response(
    request: Request,
    *,
    status_code: int,
    title: str,
    detail: str,
    code: str,
    headers: dict[str, str] | None = None,
    extensions: dict[str, Any] | None = None,
) -> JSONResponse:
    """Build an RFC 9457 ``application/problem+json`` response."""
    body: dict[str, Any] = {
        "type": f"{PROBLEM_BASE_URI}/{code}",
        "title": title,
        "status": status_code,
        "detail": detail,
        "instance": request.url.path,
        "code": code,
        "request_id": get_request_id(request),
    }
    if extensions:
        for key, value in extensions.items():
            body.setdefault(key, value)
    return JSONResponse(
        status_code=status_code,
        content=body,
        media_type=PROBLEM_MEDIA_TYPE,
        headers=headers,
    )


def _sanitize_validation_errors(errors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    sanitized: list[dict[str, Any]] = []
    for err in errors:
        item: dict[str, Any] = {
            "loc": list(err.get("loc", [])),
            "msg": str(err.get("msg", "")),
            "type": str(err.get("type", "")),
        }
        sanitized.append(item)
    return sanitized


def register_exception_handlers(app: FastAPI) -> None:
    """Attach handlers so every error leaves the API as Problem Details."""

    @app.exception_handler(AppError)
    async def _handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        return problem_response(
            request,
            status_code=exc.status_code,
            title=exc.title,
            detail=exc.detail,
            code=exc.code,
            headers=exc.headers,
            extensions=exc.extensions,
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return problem_response(
            request,
            status_code=422,
            title="Validation Error",
            detail="Request payload failed validation",
            code="validation_error",
            extensions={"errors": _sanitize_validation_errors(list(exc.errors()))},
        )

    @app.exception_handler(StarletteHTTPException)
    async def _handle_http(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        title, code = _STATUS_CODES.get(
            exc.status_code, ("HTTP Error", f"http_{exc.status_code}")
        )
        detail = exc.detail if isinstance(exc.detail, str) else title
        return problem_response(
            request,
            status_code=exc.status_code,
            title=title,
            detail=detail,
            code=code,
            headers=dict(exc.headers) if exc.headers else None,
        )

    @app.exception_handler(Exception)
    async def _handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return problem_response(
            request,
            status_code=500,
            title="Internal Server Error",
            detail="An unexpected error occurred",
            code="internal_error",
        )
