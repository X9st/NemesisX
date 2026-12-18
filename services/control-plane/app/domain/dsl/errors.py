"""Error types for the Asset DSL; all map to RFC 9457 422 responses."""

from __future__ import annotations

from app.core.errors import AppError


class DslError(AppError):
    """Base error for invalid asset queries."""

    status_code = 422
    title = "Invalid Asset Query"
    code = "invalid_asset_query"

    def __init__(self, detail: str, *, position: int | None = None) -> None:
        extensions = {"position": position} if position is not None else None
        super().__init__(detail, extensions=extensions)


class DslSyntaxError(DslError):
    """Malformed query syntax."""

    code = "dsl_syntax_error"


class DslLimitError(DslError):
    """Query exceeds structural safety limits (depth / conditions)."""

    code = "dsl_limit_exceeded"


class DslValidationError(DslError):
    """Syntactically valid query that violates field/type rules."""

    code = "dsl_validation_error"
