"""Compile Asset DSL AST into parameterized SQLAlchemy expressions.

No SQL text is ever concatenated from user input: every literal becomes a
bound parameter through SQLAlchemy column comparisons / functions.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Final, cast

from sqlalchemy import ColumnElement, Text, and_, func, not_, or_, select
from sqlalchemy import cast as sa_cast

from app.domain.dsl.ast import (
    MAX_CONDITIONS,
    MAX_DEPTH,
    AndExpr,
    Comparison,
    Expr,
    InList,
    NotExpr,
    OrExpr,
    Scalar,
    ast_depth,
)
from app.domain.dsl.errors import DslLimitError, DslValidationError
from app.domain.dsl.parser import parse_query
from app.domain.enums import AssetSource, AssetType
from app.domain.models.asset import Asset
from app.domain.models.finding import Finding


class FieldKind(StrEnum):
    ENUM = "enum"
    STRING = "string"
    INTEGER = "integer"
    FLOAT = "float"
    STRING_LIST = "string_list"
    BOOLEAN = "boolean"


@dataclass(frozen=True, slots=True)
class FieldSpec:
    kind: FieldKind
    allowed_ops: frozenset[str]
    enum_values: frozenset[str] | None = None


_COMPARE = frozenset({"=", "!=", ">", "<", ">=", "<="})
_EQUALITY = frozenset({"=", "!=", "~", "IN"})
_ENUM_OPS = frozenset({"=", "!=", "IN"})
_ORDERED = frozenset({"=", "!=", ">", "<", ">=", "<=", "IN"})

ASSET_FIELDS: Final[dict[str, FieldSpec]] = {
    "type": FieldSpec(
        FieldKind.ENUM, _ENUM_OPS, frozenset(member.value for member in AssetType)
    ),
    "host": FieldSpec(FieldKind.STRING, _EQUALITY),
    "port": FieldSpec(FieldKind.INTEGER, _ORDERED),
    "tag": FieldSpec(FieldKind.STRING_LIST, _EQUALITY),
    "tech": FieldSpec(FieldKind.STRING_LIST, _EQUALITY),
    "source": FieldSpec(
        FieldKind.ENUM, _ENUM_OPS, frozenset(member.value for member in AssetSource)
    ),
    "risk": FieldSpec(FieldKind.FLOAT, _ORDERED),
    "has_finding": FieldSpec(FieldKind.BOOLEAN, frozenset({"=", "!="})),
}

_MAX_STRING_LENGTH = 512
_MAX_IN_VALUES = 50


@dataclass(frozen=True, slots=True)
class CompiledAssetQuery:
    """Compiled, tenant-agnostic WHERE clause plus structural stats."""

    where: ColumnElement[bool]
    condition_count: int
    depth: int


def _like_pattern(raw: str) -> str:
    escaped = raw.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _count_conditions(expr: Expr) -> int:
    if isinstance(expr, (Comparison, InList)):
        return 1
    if isinstance(expr, NotExpr):
        return _count_conditions(expr.operand)
    return sum(_count_conditions(child) for child in expr.children)


class _Compiler:
    def __init__(self, workspace_id: uuid.UUID) -> None:
        self._workspace_id = workspace_id

    def compile(self, expr: Expr) -> ColumnElement[bool]:
        if isinstance(expr, Comparison):
            return self._compile_comparison(expr)
        if isinstance(expr, InList):
            return self._compile_in_list(expr)
        if isinstance(expr, NotExpr):
            return not_(self.compile(expr.operand))
        if isinstance(expr, AndExpr):
            return and_(*(self.compile(child) for child in expr.children))
        if isinstance(expr, OrExpr):
            return or_(*(self.compile(child) for child in expr.children))
        raise DslValidationError("unsupported expression node")

    # -- validation helpers ---------------------------------------------
    def _spec(self, field: str, position: int) -> FieldSpec:
        spec = ASSET_FIELDS.get(field)
        if spec is None:
            allowed = ", ".join(sorted(ASSET_FIELDS))
            raise DslValidationError(
                f"unknown field {field!r}; allowed fields: {allowed}", position=position
            )
        return spec

    def _validate_scalar(self, field: str, spec: FieldSpec, value: Scalar, pos: int) -> Scalar:
        if spec.kind is FieldKind.STRING:
            if not isinstance(value, str):
                raise DslValidationError(
                    f"field {field!r} expects a string value", position=pos
                )
            if len(value) > _MAX_STRING_LENGTH:
                raise DslValidationError(
                    f"value for field {field!r} is too long (max {_MAX_STRING_LENGTH})",
                    position=pos,
                )
            return value
        if spec.kind is FieldKind.INTEGER:
            if isinstance(value, bool) or not isinstance(value, int):
                raise DslValidationError(
                    f"field {field!r} expects an integer value", position=pos
                )
            if field == "port" and not 0 <= value <= 65535:
                raise DslValidationError(
                    "field 'port' must be between 0 and 65535", position=pos
                )
            return value
        if spec.kind is FieldKind.FLOAT:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise DslValidationError(
                    f"field {field!r} expects a numeric value", position=pos
                )
            return float(value)
        if spec.kind is FieldKind.ENUM:
            if not isinstance(value, str) or value not in (spec.enum_values or frozenset()):
                allowed = ", ".join(sorted(spec.enum_values or frozenset()))
                raise DslValidationError(
                    f"invalid value for field {field!r}; expected one of: {allowed}",
                    position=pos,
                )
            return value
        if spec.kind is FieldKind.STRING_LIST:
            if not isinstance(value, str):
                raise DslValidationError(
                    f"field {field!r} expects a string value", position=pos
                )
            if not value or len(value) > _MAX_STRING_LENGTH:
                raise DslValidationError(
                    f"value for field {field!r} must be 1..{_MAX_STRING_LENGTH} characters",
                    position=pos,
                )
            return value
        if spec.kind is FieldKind.BOOLEAN:
            if not isinstance(value, bool):
                raise DslValidationError(
                    f"field {field!r} expects true or false", position=pos
                )
            return value
        raise DslValidationError(f"unsupported field kind for {field!r}", position=pos)

    def _check_operator(self, field: str, spec: FieldSpec, op: str, pos: int) -> None:
        if op not in spec.allowed_ops:
            allowed = ", ".join(sorted(spec.allowed_ops))
            raise DslValidationError(
                f"operator {op!r} is not allowed for field {field!r} "
                f"(allowed: {allowed})",
                position=pos,
            )

    # -- predicate compilation ------------------------------------------
    def _compile_comparison(self, node: Comparison) -> ColumnElement[bool]:
        field, op, pos = node.field, node.operator, node.position
        spec = self._spec(field, pos)
        if op not in _COMPARE and op != "~":
            raise DslValidationError(
                f"unsupported operator {op!r}", position=pos
            )
        self._check_operator(field, spec, op, pos)
        value = self._validate_scalar(field, spec, node.value, pos)

        if field == "type":
            return self._enum_comparison(Asset.asset_type, AssetType, op, str(value))
        if field == "source":
            return self._enum_comparison(Asset.source, AssetSource, op, str(value))
        if field == "host":
            return self._host_comparison(op, str(value))
        if field == "tag":
            return self._tag_comparison(op, str(value))
        if field == "tech":
            return self._tech_comparison(op, str(value))
        if field == "port":
            return self._numeric_comparison(Asset.port, op, value)
        if field == "risk":
            return self._numeric_comparison(Asset.risk_score, op, value)
        if field == "has_finding":
            return self._has_finding_comparison(op, bool(value))
        raise DslValidationError(f"unhandled field {field!r}", position=pos)

    def _enum_comparison(
        self,
        column: Any,
        enum_cls: type[StrEnum],
        op: str,
        value: str,
    ) -> ColumnElement[bool]:
        member = enum_cls(value)
        if op == "=":
            return cast(ColumnElement[bool], column == member)
        if op == "!=":
            return cast(ColumnElement[bool], column != member)
        raise DslValidationError(f"operator {op!r} is not supported for enum fields")

    def _host_comparison(self, op: str, value: str) -> ColumnElement[bool]:
        if op == "=":
            return Asset.normalized_host == value.lower()
        if op == "!=":
            return Asset.normalized_host != value.lower()
        if op == "~":
            return cast(
                ColumnElement[bool],
                Asset.normalized_host.ilike(_like_pattern(value), escape="\\"),
            )
        raise DslValidationError(f"operator {op!r} is not supported for field 'host'")

    def _tag_comparison(self, op: str, value: str) -> ColumnElement[bool]:
        if op == "=":
            return Asset.tags.contains([value])
        if op == "!=":
            return not_(Asset.tags.contains([value]))
        if op == "~":
            joined: Any = func.array_to_string(Asset.tags, ",")
            return cast(
                ColumnElement[bool], joined.ilike(_like_pattern(value), escape="\\")
            )
        raise DslValidationError(f"operator {op!r} is not supported for field 'tag'")

    def _tech_comparison(self, op: str, value: str) -> ColumnElement[bool]:
        if op == "=":
            return Asset.tech_stack.contains([value])
        if op == "!=":
            return not_(Asset.tech_stack.contains([value]))
        if op == "~":
            lowered: Any = func.lower(sa_cast(Asset.tech_stack, Text))
            pattern = _like_pattern(value).lower()
            return cast(ColumnElement[bool], lowered.like(pattern, escape="\\"))
        raise DslValidationError(f"operator {op!r} is not supported for field 'tech'")

    def _numeric_comparison(
        self, column: Any, op: str, value: Scalar
    ) -> ColumnElement[bool]:
        if op == "=":
            return cast(ColumnElement[bool], column == value)
        if op == "!=":
            return cast(ColumnElement[bool], column != value)
        if op == ">":
            return cast(ColumnElement[bool], column > value)
        if op == "<":
            return cast(ColumnElement[bool], column < value)
        if op == ">=":
            return cast(ColumnElement[bool], column >= value)
        if op == "<=":
            return cast(ColumnElement[bool], column <= value)
        raise DslValidationError(f"operator {op!r} is not supported for numeric fields")

    def _has_finding_comparison(self, op: str, value: bool) -> ColumnElement[bool]:
        exists_clause = (
            select(Finding.id)
            .where(
                Finding.asset_id == Asset.id,
                Finding.workspace_id == self._workspace_id,
                Finding.deleted_at.is_(None),
            )
            .exists()
        )
        if value:
            return exists_clause if op == "=" else not_(exists_clause)
        return not_(exists_clause) if op == "=" else exists_clause

    def _compile_in_list(self, node: InList) -> ColumnElement[bool]:
        field, pos = node.field, node.position
        spec = self._spec(field, pos)
        self._check_operator(field, spec, "IN", pos)
        if len(node.values) > _MAX_IN_VALUES:
            raise DslLimitError(
                f"IN list exceeds maximum of {_MAX_IN_VALUES} values", position=pos
            )
        values = [self._validate_scalar(field, spec, v, pos) for v in node.values]

        if field == "type":
            return cast(
                ColumnElement[bool],
                Asset.asset_type.in_([AssetType(str(v)) for v in values]),
            )
        if field == "source":
            return cast(
                ColumnElement[bool],
                Asset.source.in_([AssetSource(str(v)) for v in values]),
            )
        if field == "host":
            return cast(
                ColumnElement[bool],
                Asset.normalized_host.in_([str(v).lower() for v in values]),
            )
        if field == "port":
            return cast(ColumnElement[bool], Asset.port.in_(values))
        if field == "risk":
            return cast(
                ColumnElement[bool], Asset.risk_score.in_([float(v) for v in values])
            )
        if field == "tag":
            return cast(ColumnElement[bool], Asset.tags.overlap([str(v) for v in values]))
        if field == "tech":
            return or_(*(Asset.tech_stack.contains([str(v)]) for v in values))
        raise DslValidationError(
            f"operator 'IN' is not allowed for field {field!r}", position=pos
        )


def compile_asset_query(query: str, *, workspace_id: uuid.UUID) -> CompiledAssetQuery:
    """Parse, validate and compile an Asset DSL query."""
    expr = parse_query(query)
    depth = ast_depth(expr)
    if depth > MAX_DEPTH:
        raise DslLimitError(f"query exceeds maximum nesting depth of {MAX_DEPTH}")
    conditions = _count_conditions(expr)
    if conditions > MAX_CONDITIONS:
        raise DslLimitError(f"query exceeds maximum of {MAX_CONDITIONS} conditions")
    where = _Compiler(workspace_id).compile(expr)
    return CompiledAssetQuery(where=where, condition_count=conditions, depth=depth)


__all__ = [
    "ASSET_FIELDS",
    "CompiledAssetQuery",
    "FieldKind",
    "FieldSpec",
    "compile_asset_query",
]
