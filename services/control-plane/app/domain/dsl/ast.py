"""AST node definitions and safety limits for the Asset DSL."""

from __future__ import annotations

from dataclasses import dataclass

MAX_DEPTH = 6
MAX_CONDITIONS = 20
MAX_IN_VALUES = 50
MAX_QUERY_LENGTH = 4096

Scalar = str | int | float | bool


@dataclass(frozen=True, slots=True)
class Comparison:
    """``field op value`` predicate."""

    field: str
    operator: str
    value: Scalar
    position: int


@dataclass(frozen=True, slots=True)
class InList:
    """``field IN (v1, v2, ...)`` predicate."""

    field: str
    values: tuple[Scalar, ...]
    position: int


@dataclass(frozen=True, slots=True)
class NotExpr:
    """Logical negation."""

    operand: Expr
    position: int


@dataclass(frozen=True, slots=True)
class AndExpr:
    """Logical conjunction of two or more expressions."""

    children: tuple[Expr, ...]


@dataclass(frozen=True, slots=True)
class OrExpr:
    """Logical disjunction of two or more expressions."""

    children: tuple[Expr, ...]


Expr = Comparison | InList | NotExpr | AndExpr | OrExpr


def ast_depth(expr: Expr) -> int:
    """Return the nesting depth of an AST (leaf = 1)."""
    if isinstance(expr, (Comparison, InList)):
        return 1
    if isinstance(expr, NotExpr):
        return 1 + ast_depth(expr.operand)
    return 1 + max((ast_depth(child) for child in expr.children), default=0)
