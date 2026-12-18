"""Recursive-descent parser for the Asset DSL.

Grammar (case-insensitive keywords, standard precedence NOT > AND > OR)::

    query      := or_expr EOF
    or_expr    := and_expr ( OR and_expr )*
    and_expr   := not_expr ( AND not_expr )*
    not_expr   := NOT not_expr | primary
    primary    := '(' or_expr ')' | predicate
    predicate  := IDENT op value
                | IDENT IN '(' value ( ',' value )* ')'
"""

from __future__ import annotations

from app.domain.dsl.ast import (
    MAX_CONDITIONS,
    MAX_DEPTH,
    MAX_IN_VALUES,
    AndExpr,
    Comparison,
    Expr,
    InList,
    NotExpr,
    OrExpr,
    Scalar,
)
from app.domain.dsl.errors import DslLimitError, DslSyntaxError
from app.domain.dsl.lexer import Token, TokenKind, is_keyword, tokenize

_RESERVED = frozenset({"AND", "OR", "NOT", "IN", "TRUE", "FALSE"})


class Parser:
    """Stateful parser turning a token stream into an AST."""

    def __init__(self, tokens: list[Token]) -> None:
        self._tokens = tokens
        self._index = 0
        self._conditions = 0
        self._depth = 0

    def parse(self) -> Expr:
        if self._peek().kind is TokenKind.EOF:
            raise DslSyntaxError("query is empty", position=0)
        expr = self._parse_or()
        trailing = self._peek()
        if trailing.kind is not TokenKind.EOF:
            raise DslSyntaxError(
                f"unexpected token {trailing.value!r}", position=trailing.position
            )
        return expr

    # -- helpers ---------------------------------------------------------
    def _peek(self) -> Token:
        return self._tokens[self._index]

    def _advance(self) -> Token:
        token = self._tokens[self._index]
        if token.kind is not TokenKind.EOF:
            self._index += 1
        return token

    def _match_keyword(self, word: str) -> Token | None:
        token = self._peek()
        if is_keyword(token, word):
            self._advance()
            return token
        return None

    def _expect(self, kind: TokenKind, message: str) -> Token:
        token = self._peek()
        if token.kind is not kind:
            raise DslSyntaxError(message, position=token.position)
        return self._advance()

    def _enter_depth(self, position: int) -> None:
        self._depth += 1
        if self._depth > MAX_DEPTH:
            raise DslLimitError(
                f"query exceeds maximum nesting depth of {MAX_DEPTH}", position=position
            )

    def _leave_depth(self) -> None:
        self._depth -= 1

    def _count_condition(self, position: int) -> None:
        self._conditions += 1
        if self._conditions > MAX_CONDITIONS:
            raise DslLimitError(
                f"query exceeds maximum of {MAX_CONDITIONS} conditions", position=position
            )

    # -- grammar ---------------------------------------------------------
    def _parse_or(self) -> Expr:
        parts = [self._parse_and()]
        while self._match_keyword("OR"):
            parts.append(self._parse_and())
        return parts[0] if len(parts) == 1 else OrExpr(tuple(parts))

    def _parse_and(self) -> Expr:
        parts = [self._parse_not()]
        while self._match_keyword("AND"):
            parts.append(self._parse_not())
        return parts[0] if len(parts) == 1 else AndExpr(tuple(parts))

    def _parse_not(self) -> Expr:
        keyword = self._match_keyword("NOT")
        if keyword is None:
            return self._parse_primary()
        self._enter_depth(keyword.position)
        try:
            operand = self._parse_not()
        finally:
            self._leave_depth()
        return NotExpr(operand, keyword.position)

    def _parse_primary(self) -> Expr:
        token = self._peek()
        if token.kind is TokenKind.LPAREN:
            self._advance()
            self._enter_depth(token.position)
            try:
                expr = self._parse_or()
            finally:
                self._leave_depth()
            self._expect(TokenKind.RPAREN, "expected ')' to close group")
            return expr
        if token.kind is TokenKind.IDENT and token.value.upper() not in _RESERVED:
            return self._parse_predicate()
        raise DslSyntaxError(
            f"expected a field name or '(' but found {token.value or 'end of query'!r}",
            position=token.position,
        )

    def _parse_predicate(self) -> Expr:
        field_token = self._advance()
        field_name = field_token.value.lower()

        if self._match_keyword("IN") is not None:
            values = self._parse_value_list()
            self._count_condition(field_token.position)
            return InList(field_name, values, field_token.position)

        op_token = self._peek()
        if op_token.kind is not TokenKind.OPERATOR:
            raise DslSyntaxError(
                f"expected operator (=, !=, ~, >, <, >=, <=) or IN after field "
                f"{field_name!r}",
                position=op_token.position,
            )
        self._advance()
        value = self._parse_value()
        self._count_condition(field_token.position)
        return Comparison(field_name, op_token.value, value, field_token.position)

    def _parse_value_list(self) -> tuple[Scalar, ...]:
        self._expect(TokenKind.LPAREN, "expected '(' after IN")
        values: list[Scalar] = [self._parse_value()]
        while self._peek().kind is TokenKind.COMMA:
            self._advance()
            values.append(self._parse_value())
            if len(values) > MAX_IN_VALUES:
                token = self._peek()
                raise DslLimitError(
                    f"IN list exceeds maximum of {MAX_IN_VALUES} values",
                    position=token.position,
                )
        closing = self._expect(TokenKind.RPAREN, "expected ')' or ',' in IN list")
        if len(values) > MAX_IN_VALUES:
            raise DslLimitError(
                f"IN list exceeds maximum of {MAX_IN_VALUES} values",
                position=closing.position,
            )
        return tuple(values)

    def _parse_value(self) -> Scalar:
        token = self._peek()
        if token.kind is TokenKind.STRING:
            self._advance()
            return token.value
        if token.kind is TokenKind.NUMBER:
            self._advance()
            return float(token.value) if "." in token.value else int(token.value)
        if token.kind is TokenKind.IDENT and token.value.upper() in {"TRUE", "FALSE"}:
            self._advance()
            return token.value.upper() == "TRUE"
        raise DslSyntaxError(
            "expected a quoted string, number or boolean value", position=token.position
        )


def parse_query(query: str) -> Expr:
    """Tokenize and parse an Asset DSL query string into an AST."""
    if query is None or not query.strip():
        raise DslSyntaxError("query is empty", position=0)
    return Parser(tokenize(query)).parse()
