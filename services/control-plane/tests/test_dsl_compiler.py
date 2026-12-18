"""Unit tests for the Asset DSL: lexer, parser, limits and SQL compilation."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.sql import ColumnElement

from app.domain.dsl import (
    DslLimitError,
    DslSyntaxError,
    DslValidationError,
    compile_asset_query,
    parse_query,
)
from app.domain.dsl.ast import AndExpr, Comparison, InList, NotExpr, OrExpr

WS_ID = uuid.UUID("0190f3a0-0000-7000-8000-000000000001")


def _compile(query: str) -> ColumnElement[bool]:
    return compile_asset_query(query, workspace_id=WS_ID).where


def _sql_and_params(expression: ColumnElement[bool]) -> tuple[str, dict[str, object]]:
    compiled = expression.compile()
    return str(compiled), dict(compiled.params)


# ---------------------------------------------------------------------------
# Parsing & precedence
# ---------------------------------------------------------------------------
def test_parse_precedence_not_and_or() -> None:
    expr = parse_query('type = "WEB_APP" OR risk >= 7.0 AND NOT tag = "internal"')
    assert isinstance(expr, OrExpr)
    assert isinstance(expr.children[0], Comparison)
    right = expr.children[1]
    assert isinstance(right, AndExpr)
    assert isinstance(right.children[0], Comparison)
    assert isinstance(right.children[1], NotExpr)


def test_parse_parentheses_override_precedence() -> None:
    expr = parse_query('(type = "WEB_APP" OR type = "API_ENDPOINT") AND risk > 5')
    assert isinstance(expr, AndExpr)
    assert isinstance(expr.children[0], OrExpr)
    assert isinstance(expr.children[1], Comparison)


def test_parse_in_list_and_booleans() -> None:
    expr = parse_query('tag IN ("prod", "external") AND has_finding = true')
    assert isinstance(expr, AndExpr)
    in_node = expr.children[0]
    assert isinstance(in_node, InList)
    assert in_node.values == ("prod", "external")
    bool_node = expr.children[1]
    assert isinstance(bool_node, Comparison)
    assert bool_node.value is True


def test_field_names_and_keywords_are_case_insensitive() -> None:
    expr = parse_query('TYPE = "WEB_APP" and RISK >= 7')
    assert isinstance(expr, AndExpr)
    assert isinstance(expr.children[0], Comparison)
    assert expr.children[0].field == "type"


# ---------------------------------------------------------------------------
# Compilation is parameterized (no SQL injection through literals)
# ---------------------------------------------------------------------------
DOC_EXAMPLE = (
    '(type = "WEB_APP" OR type = "API_ENDPOINT") AND tech ~ "spring" '
    'AND tag IN ("prod", "external") AND risk >= 7.0'
)


def test_doc_example_compiles_to_parameterized_sql() -> None:
    compiled = compile_asset_query(DOC_EXAMPLE, workspace_id=WS_ID)
    sql, params = _sql_and_params(compiled.where)

    assert compiled.condition_count == 5
    assert "assets.asset_type =" in sql
    assert "assets.tech_stack" in sql
    assert "assets.tags &&" in sql
    assert "assets.risk_score >=" in sql
    assert "web_app" not in sql.lower()
    assert "spring" not in sql.lower()
    values: list[object] = []
    for value in params.values():
        if isinstance(value, list):
            values.extend(value)
        else:
            values.append(value)
    assert "WEB_APP" in values
    assert "API_ENDPOINT" in values
    assert "spring-boot" not in values  # ensure no accidental literal leakage


def test_malicious_literal_is_bound_not_inlined() -> None:
    malicious = "x' OR '1'='1'); DROP TABLE assets; --"
    where = _compile(f'host = "{malicious}"')
    sql, params = _sql_and_params(where)

    assert "DROP TABLE" not in sql.upper()
    assert "OR '1'='1'" not in sql
    assert malicious.lower() not in sql.lower()
    assert malicious.lower() in [str(v).lower() for v in params.values()]


def test_wildcard_characters_are_escaped_for_like() -> None:
    where = _compile('host ~ "50%_test"')
    sql, params = _sql_and_params(where)

    assert "LIKE" in sql.upper()
    assert "ESCAPE" in sql.upper()
    assert "%50\\%\\_test%" in [str(v) for v in params.values()]


# ---------------------------------------------------------------------------
# All fields & operators compile
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "query",
    [
        'type = "WEB_APP"',
        'type != "DOMAIN"',
        'type IN ("WEB_APP", "API_ENDPOINT")',
        'host = "API.Example.com"',
        'host != "internal.local"',
        'host ~ "example"',
        'host IN ("a.example.com", "b.example.com")',
        "port = 443",
        "port != 22",
        "port > 1024",
        "port <= 65535",
        "port IN (80, 443)",
        'tag = "prod"',
        'tag != "internal"',
        'tag ~ "prod"',
        'tag IN ("prod", "external")',
        'tech = "spring-boot"',
        'tech != "nginx"',
        'tech ~ "spring"',
        'tech IN ("nginx", "vue")',
        'source = "SAST_EXTRACTED"',
        'source != "MANUAL"',
        'source IN ("EXTERNAL_SYNC", "SAST_EXTRACTED")',
        "risk = 7.5",
        "risk > 4",
        "risk >= 7.0",
        "risk < 9",
        "risk <= 10.0",
        "risk IN (1.0, 2.5, 9.9)",
        "has_finding = true",
        "has_finding != false",
        'NOT (type = "DOMAIN" OR tag = "internal")',
    ],
)
def test_each_supported_predicate_compiles(query: str) -> None:
    compiled = compile_asset_query(query, workspace_id=WS_ID)
    sql, _ = _sql_and_params(compiled.where)
    assert sql
    assert compiled.depth <= 6
    assert compiled.condition_count >= 1


# ---------------------------------------------------------------------------
# Depth / condition limits
# ---------------------------------------------------------------------------
def test_six_nested_parentheses_allowed_seven_rejected() -> None:
    ok_query = "(" * 6 + 'type = "WEB_APP"' + ")" * 6
    assert compile_asset_query(ok_query, workspace_id=WS_ID).depth == 1

    too_deep = "(" * 7 + 'type = "WEB_APP"' + ")" * 7
    with pytest.raises(DslLimitError) as exc_info:
        compile_asset_query(too_deep, workspace_id=WS_ID)
    assert exc_info.value.code == "dsl_limit_exceeded"
    assert exc_info.value.status_code == 422
    assert exc_info.value.extensions["position"] is not None


def test_not_chain_depth_limit() -> None:
    ok_query = "NOT " * 5 + 'type = "WEB_APP"'
    assert compile_asset_query(ok_query, workspace_id=WS_ID).depth == 6

    too_deep = "NOT " * 6 + 'type = "WEB_APP"'
    with pytest.raises(DslLimitError):
        compile_asset_query(too_deep, workspace_id=WS_ID)


def test_twenty_conditions_allowed_twenty_one_rejected() -> None:
    ok_query = " AND ".join(f"risk >= {index}" for index in range(20))
    compiled = compile_asset_query(ok_query, workspace_id=WS_ID)
    assert compiled.condition_count == 20

    too_many = " AND ".join(f"risk >= {index}" for index in range(21))
    with pytest.raises(DslLimitError, match="20 conditions"):
        compile_asset_query(too_many, workspace_id=WS_ID)


def test_in_list_counts_as_single_condition_but_caps_values() -> None:
    fifty = ", ".join(f'"t{index}"' for index in range(50))
    compiled = compile_asset_query(f"tag IN ({fifty})", workspace_id=WS_ID)
    assert compiled.condition_count == 1

    fifty_one = ", ".join(f'"t{index}"' for index in range(51))
    with pytest.raises(DslLimitError, match="maximum of 50 values"):
        compile_asset_query(f"tag IN ({fifty_one})", workspace_id=WS_ID)


def test_query_length_limit() -> None:
    with pytest.raises(DslSyntaxError, match="maximum length"):
        compile_asset_query("risk >= 1 AND " * 400, workspace_id=WS_ID)


# ---------------------------------------------------------------------------
# Syntax errors -> 422 with position
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "query",
    [
        "",
        "   ",
        '(',
        'type = "unterminated',
        'type == "WEB_APP"',
        'type = WEB_APP',
        'type = "WEB_APP" AND',
        'type = "WEB_APP"; DROP TABLE assets',
        'tag IN ()',
        'tag IN ("a" "b")',
        'risk >= ',
        'risk >= 1.2.3',
        'AND type = "WEB_APP"',
        'type "WEB_APP"',
    ],
)
def test_invalid_syntax_raises_422(query: str) -> None:
    with pytest.raises(DslSyntaxError) as exc_info:
        compile_asset_query(query, workspace_id=WS_ID)
    assert exc_info.value.status_code == 422
    assert exc_info.value.code == "dsl_syntax_error"


# ---------------------------------------------------------------------------
# Semantic validation errors
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("query", "message_part"),
    [
        ('unknown_field = "x"', "unknown field"),
        ('type = "web_app"', "invalid value"),
        ('source = "MADE_UP"', "invalid value"),
        ('type ~ "WEB"', "not allowed"),
        ('risk ~ "7"', "not allowed"),
        ('has_finding > true', "not allowed"),
        ('has_finding IN (true)', "not allowed"),
        ('port = "443"', "integer"),
        ("port = 70000", "between 0 and 65535"),
        ("risk = true", "numeric"),
        ('host = 123', "string"),
        ("tag = 5", "string"),
        ('has_finding = "yes"', "true or false"),
        ('host IN ("ok.example.com", 42)', "string"),
        ('type IN ("WEB_APP", 7)', "invalid value"),
    ],
)
def test_semantic_errors_raise_validation_error(query: str, message_part: str) -> None:
    with pytest.raises(DslValidationError) as exc_info:
        compile_asset_query(query, workspace_id=WS_ID)
    assert message_part in str(exc_info.value.detail)
    assert exc_info.value.status_code == 422
    assert exc_info.value.code == "dsl_validation_error"
