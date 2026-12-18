"""Tree-sitter based extractors for Python, Go, Java and TypeScript.

Each extractor walks the real syntax tree produced by tree-sitter and emits
routes (framework + method + auth posture) and high-risk sink hypotheses.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import tree_sitter_go
import tree_sitter_java
import tree_sitter_python
import tree_sitter_typescript
from tree_sitter import Language, Node

from app.core.ids import uuid7
from app.sast.models import (
    ConfidenceLevel,
    HypothesisCategory,
    SASTHypothesis,
    SASTRoute,
)

PYTHON = "python"
GO = "go"
JAVA = "java"
TYPESCRIPT = "typescript"

_LANGUAGES: dict[str, Language] = {
    PYTHON: Language(tree_sitter_python.language()),
    GO: Language(tree_sitter_go.language()),
    JAVA: Language(tree_sitter_java.language()),
    TYPESCRIPT: Language(tree_sitter_typescript.language_typescript()),
    "tsx": Language(tree_sitter_typescript.language_tsx()),
}

EXTENSION_LANGUAGE: dict[str, str] = {
    ".py": PYTHON,
    ".go": GO,
    ".java": JAVA,
    ".ts": TYPESCRIPT,
    ".tsx": "tsx",
}

_SQL_KEYWORD_RE = re.compile(r"(?i)\b(select|insert|update|delete|drop)\b")
_SUSPICIOUS_PATH_RE = re.compile(r"(?i)(debug|internal|hidden|admin|actuator|console)")

_PY_AUTH_HINTS = (
    "require_auth",
    "get_current_user",
    "current_user",
    "jwt_required",
    "login_required",
    "oauth2",
    "security(",
    "authenticate",
)
_GO_AUTH_HINTS = (
    "authmiddleware",
    "requireauth",
    "jwtauth",
    "authenticate",
    "authrequired",
    "middleware.auth",
)
_JAVA_AUTH_HINTS = (
    "preauthorize",
    "secured",
    "rolesallowed",
    "authenticationprincipal",
    "@authenticated",
)
_TS_AUTH_HINTS = (
    "requireauth",
    "isauth",
    "authenticated",
    "authmiddleware",
    "verifytoken",
    "requirerole",
    "jwtauth",
    "passport.authenticate",
)

_PY_ROUTE_METHODS = {"get", "post", "put", "delete", "patch", "options", "head"}


def _text(node: Node, code: bytes) -> str:
    return code[node.start_byte : node.end_byte].decode("utf-8", "replace")


def _strip_quotes(raw: str) -> str:
    value = raw.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"', "`"}:
        return value[1:-1]
    return value


def _string_literal_value(node: Node, code: bytes) -> str | None:
    text = _text(node, code).strip()
    if not text:
        return None
    if text[0] in {"'", '"', "`"}:
        return _strip_quotes(text)
    return None


def _snippet(text: str, limit: int = 240) -> str:
    compact = " ".join(text.split())
    return compact if len(compact) <= limit else compact[: limit - 3] + "..."


def _has_auth(text: str, hints: tuple[str, ...]) -> bool:
    lowered = text.lower()
    return any(hint in lowered for hint in hints)


def _line(node: Node) -> tuple[int, int]:
    return node.start_point[0] + 1, node.end_point[0] + 1


def _walk(node: Node) -> list[Node]:
    out: list[Node] = []
    stack = [node]
    while stack:
        current = stack.pop()
        out.append(current)
        stack.extend(reversed(current.named_children))
    return out


def _looks_dynamic(node: Node, code: bytes, *, param_hints: tuple[str, ...] = ()) -> bool:
    """Heuristic: an expression flows from user input rather than a literal."""
    if node.type in {
        "binary_expression",
        "binary_operator",
        "concatenation_expression",
        "template_string",
    }:
        return True
    text = _text(node, code)
    stripped = text.strip()
    if re.match(r"^[fF][\"']", stripped) and "{" in stripped:
        return True
    if stripped.startswith(('"', "'", "`")) and stripped.count(stripped[0]) >= 2:
        # Template strings with interpolation are dynamic; plain literals are not.
        return "${" in stripped
    lowered = stripped.lower()
    if any(hint in lowered for hint in param_hints):
        return True
    if node.type in {
        "identifier",
        "attribute",
        "member_expression",
        "selector_expression",
        "subscript_expression",
        "call_expression",
        "call",
    }:
        return True
    return False


@dataclass(slots=True)
class _Extraction:
    routes: list[SASTRoute]
    hypotheses: list[SASTHypothesis]


def _hypothesis(
    *,
    category: HypothesisCategory,
    confidence: ConfidenceLevel,
    file_path: str,
    node: Node,
    code: bytes,
    hint: str,
    http_method: str | None = None,
    route_path: str | None = None,
) -> SASTHypothesis:
    start, end = _line(node)
    return SASTHypothesis(
        hypothesis_id=str(uuid7()),
        category=category,
        confidence=confidence,
        http_method=http_method,
        route_path=route_path,
        file_path=file_path,
        start_line=start,
        end_line=end,
        code_snippet=_snippet(_text(node, code)),
        verification_hint=hint,
    )


def _missing_auth_hypothesis(route: SASTRoute, *, node: Node, code: bytes) -> SASTHypothesis | None:
    write_methods = {"POST", "PUT", "PATCH", "DELETE"}
    if not route.requires_auth and route.http_method in write_methods:
        return _hypothesis(
            category="MISSING_AUTH",
            confidence="HIGH",
            file_path=route.file_path,
            node=node,
            code=code,
            hint=(
                f"Route {route.http_method} {route.route_path} appears to have no auth "
                "middleware; try an unauthenticated request and inspect the response."
            ),
            http_method=route.http_method,
            route_path=route.route_path,
        )
    return None


# ---------------------------------------------------------------------------
# Python (FastAPI / Flask / Django-style decorators)
# ---------------------------------------------------------------------------
