"""Tokenizer for the Asset DSL."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from app.domain.dsl.ast import MAX_QUERY_LENGTH
from app.domain.dsl.errors import DslSyntaxError


class TokenKind(StrEnum):
    IDENT = "IDENT"
    STRING = "STRING"
    NUMBER = "NUMBER"
    OPERATOR = "OPERATOR"
    LPAREN = "LPAREN"
    RPAREN = "RPAREN"
    COMMA = "COMMA"
    EOF = "EOF"


@dataclass(frozen=True, slots=True)
class Token:
    kind: TokenKind
    value: str
    position: int


_KEYWORDS = frozenset({"AND", "OR", "NOT", "IN"})
_TWO_CHAR_OPS = frozenset({"!=", ">=", "<="})
_ONE_CHAR_OPS = frozenset({"=", "~", ">", "<"})
_ESCAPES = {"n": "\n", "t": "\t", "\\": "\\", '"': '"', "'": "'"}


def _tokenize_string(text: str, start: int) -> tuple[Token, int]:
    quote = text[start]
    index = start + 1
    chars: list[str] = []
    while index < len(text):
        ch = text[index]
        if ch == "\\":
            if index + 1 >= len(text):
                raise DslSyntaxError("unterminated escape sequence", position=index)
            escaped = text[index + 1]
            chars.append(_ESCAPES.get(escaped, escaped))
            index += 2
            continue
        if ch == quote:
            return Token(TokenKind.STRING, "".join(chars), start), index + 1
        chars.append(ch)
        index += 1
    raise DslSyntaxError("unterminated string literal", position=start)


def _tokenize_number(text: str, start: int) -> tuple[Token, int]:
    index = start
    if text[index] == "-":
        index += 1
    while index < len(text) and text[index].isdigit():
        index += 1
    if index < len(text) and text[index] == ".":
        index += 1
        if index >= len(text) or not text[index].isdigit():
            raise DslSyntaxError("malformed number literal", position=start)
        while index < len(text) and text[index].isdigit():
            index += 1
    return Token(TokenKind.NUMBER, text[start:index], start), index


def tokenize(text: str) -> list[Token]:
    """Convert a query string into tokens; raises DslSyntaxError on invalid input."""
    if len(text) > MAX_QUERY_LENGTH:
        raise DslSyntaxError(
            f"query exceeds maximum length of {MAX_QUERY_LENGTH} characters", position=0
        )

    tokens: list[Token] = []
    index = 0
    length = len(text)

    while index < length:
        ch = text[index]
        if ch.isspace():
            index += 1
            continue
        if ch == "(":
            tokens.append(Token(TokenKind.LPAREN, ch, index))
            index += 1
            continue
        if ch == ")":
            tokens.append(Token(TokenKind.RPAREN, ch, index))
            index += 1
            continue
        if ch == ",":
            tokens.append(Token(TokenKind.COMMA, ch, index))
            index += 1
            continue
        if ch in ("'", '"'):
            token, index = _tokenize_string(text, index)
            tokens.append(token)
            continue
        if ch.isdigit() or (ch == "-" and index + 1 < length and text[index + 1].isdigit()):
            token, index = _tokenize_number(text, index)
            tokens.append(token)
            continue
        if ch.isalpha() or ch == "_":
            end = index + 1
            while end < length and (text[end].isalnum() or text[end] == "_"):
                end += 1
            word = text[index:end]
            kind = TokenKind.IDENT
            tokens.append(Token(kind, word, index))
            index = end
            continue
        pair = text[index : index + 2]
        if pair in _TWO_CHAR_OPS:
            tokens.append(Token(TokenKind.OPERATOR, pair, index))
            index += 2
            continue
        if ch in _ONE_CHAR_OPS:
            tokens.append(Token(TokenKind.OPERATOR, ch, index))
            index += 1
            continue
        raise DslSyntaxError(f"unexpected character {ch!r}", position=index)

    tokens.append(Token(TokenKind.EOF, "", length))
    return tokens


def is_keyword(token: Token, word: str) -> bool:
    """Return True when the token is the given keyword (case-insensitive)."""
    return token.kind is TokenKind.IDENT and token.value.upper() in _KEYWORDS and (
        token.value.upper() == word
    )
