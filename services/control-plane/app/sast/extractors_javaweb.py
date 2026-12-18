"""Tree-sitter extractors for Java (Spring Boot) and TypeScript (Express)."""

from __future__ import annotations

import re

from tree_sitter import Node, Parser

from app.sast.base import (
    _JAVA_AUTH_HINTS,
    _LANGUAGES,
    _SQL_KEYWORD_RE,
    _SUSPICIOUS_PATH_RE,
    _TS_AUTH_HINTS,
    JAVA,
    TYPESCRIPT,
    _Extraction,
    _has_auth,
    _hypothesis,
    _line,
    _looks_dynamic,
    _missing_auth_hypothesis,
    _snippet,
    _string_literal_value,
    _text,
    _walk,
)
from app.sast.models import SASTHypothesis, SASTRoute

_JAVA_ROUTE_ANNOTATIONS = {
    "GetMapping": "GET",
    "PostMapping": "POST",
    "PutMapping": "PUT",
    "DeleteMapping": "DELETE",
    "PatchMapping": "PATCH",
}


def _annotation_info(ann_node: Node, code: bytes) -> tuple[str, str | None, str]:
    text = _text(ann_node, code)
    name_match = re.search(r"@(?:[A-Za-z0-9_]+\.)*([A-Za-z0-9_]+)", text)
    name = name_match.group(1) if name_match else ""
    path_match = re.search(r"[\"'](/[^\"']*)[\"']", text)
    return name, (path_match.group(1) if path_match else None), text


def _extract_java(code: bytes, file_path: str) -> _Extraction:
    parser = Parser(_LANGUAGES[JAVA])
    tree = parser.parse(code)
    root = tree.root_node
    routes: list[SASTRoute] = []
    hypotheses: list[SASTHypothesis] = []

    class_prefixes: dict[int, str] = {}
    for node in _walk(root):
        if node.type != "class_declaration":
            continue
        prefix = ""
        modifiers = next((c for c in node.named_children if c.type == "modifiers"), None)
        if modifiers is not None:
            for child in modifiers.named_children:
                if child.type == "annotation":
                    ann_name, ann_path, _ = _annotation_info(child, code)
                    if ann_name == "RequestMapping" and ann_path:
                        prefix = ann_path.rstrip("/")
        class_prefixes[node.start_byte] = prefix
    method_prefix: dict[int, str] = {}
    for node in _walk(root):
        if node.type == "method_declaration":
            parent = node.parent
            while parent is not None and parent.type != "class_declaration":
                parent = parent.parent
            method_prefix[node.start_byte] = (
                class_prefixes.get(parent.start_byte, "") if parent is not None else ""
            )

    for node in _walk(root):
        if node.type != "method_declaration":
            continue
        modifiers = next((c for c in node.named_children if c.type == "modifiers"), None)
        method_name_node = node.child_by_field_name("name")
        handler = _text(method_name_node, code) if method_name_node is not None else "method"
        method_text = _text(node, code)
        requires_auth = _has_auth(method_text, _JAVA_AUTH_HINTS)
        route_anns: list[tuple[str, str | None, Node]] = []
        if modifiers is not None:
            for child in modifiers.named_children:
                if child.type == "annotation":
                    ann_name, ann_path, _ = _annotation_info(child, code)
                    if ann_name in _JAVA_ROUTE_ANNOTATIONS or ann_name == "RequestMapping":
                        route_anns.append((ann_name, ann_path, child))
        for ann_name, ann_path, ann_node in route_anns:
            prefix = method_prefix.get(node.start_byte, "")
            path_value = f"{prefix}{ann_path or ''}" or "/"
            if ann_name == "RequestMapping":
                match = re.search(r"RequestMethod\.([A-Z]+)", _text(ann_node, code))
                route_method = match.group(1) if match else "GET"
            else:
                route_method = _JAVA_ROUTE_ANNOTATIONS[ann_name]
            route = SASTRoute(
                framework="spring-boot",
                http_method=route_method,
                route_path=path_value,
                handler=handler,
                requires_auth=requires_auth,
                file_path=file_path,
                start_line=_line(node)[0],
                end_line=_line(node)[1],
            )
            routes.append(route)
            missing = _missing_auth_hypothesis(route, node=node, code=code)
            if missing is not None:
                hypotheses.append(missing)
            if _SUSPICIOUS_PATH_RE.search(path_value):
                hypotheses.append(
                    _hypothesis(
                        category="HIDDEN_ROUTE",
                        confidence="MEDIUM",
                        file_path=file_path,
                        node=node,
                        code=code,
                        hint=f"Suspicious route {route_method} {path_value}; probe it directly.",
                        http_method=route_method,
                        route_path=path_value,
                    )
                )

    for node in _walk(root):
        if node.type != "method_invocation":
            continue
        name_node = node.child_by_field_name("name")
        args_node = node.child_by_field_name("arguments")
        if name_node is None or args_node is None:
            continue
        name = _text(name_node, code)
        node_text = _text(node, code)
        args_text = _text(args_node, code)
        if name in {"queryForObject", "query", "executeQuery", "executeUpdate", "update"}:
            if _SQL_KEYWORD_RE.search(args_text) and (
                "+" in args_text or "String.format" in args_text or "concat" in args_text
            ):
                hypotheses.append(
                    _hypothesis(
                        category="SQLI_SINK",
                        confidence="HIGH",
                        file_path=file_path,
                        node=node,
                        code=code,
                        hint="JDBC SQL built from concatenation; test quote/boolean payloads.",
                    )
                )
        elif name == "exec" and "Runtime" in node_text:
            if _looks_dynamic(
                args_node, code, param_hints=("id", "param", "request", "input", "cmd")
            ):
                hypotheses.append(
                    _hypothesis(
                        category="CMD_EXEC",
                        confidence="HIGH",
                        file_path=file_path,
                        node=node,
                        code=code,
                        hint="Runtime.exec with dynamic input; test with a benign echo payload.",
                    )
                )
        elif name in {"openConnection", "openStream"} and _looks_dynamic(
            node.child_by_field_name("object") or node,
            code,
            param_hints=("url", "param", "request"),
        ):
            hypotheses.append(
                _hypothesis(
                    category="SSRF_SINK",
                    confidence="MEDIUM",
                    file_path=file_path,
                    node=node,
                    code=code,
                    hint="URL connection built from dynamic input; verify SSRF protection.",
                )
            )
        elif name == "readObject" and "ObjectInputStream" in _text(root, code):
            hypotheses.append(
                _hypothesis(
                    category="DESERIALIZATION",
                    confidence="HIGH",
                    file_path=file_path,
                    node=node,
                    code=code,
                    hint="Java native deserialization; verify whether bytes are attacker controlled.",
                )
            )
    return _Extraction(routes=routes, hypotheses=hypotheses)


# ---------------------------------------------------------------------------
# TypeScript / JS (Express)
# ---------------------------------------------------------------------------
_TS_ROUTE_METHODS = {"get", "post", "put", "delete", "patch", "all"}


def _extract_typescript(code: bytes, file_path: str) -> _Extraction:
    language_key = "tsx" if file_path.endswith(".tsx") else TYPESCRIPT
    parser = Parser(_LANGUAGES[language_key])
    tree = parser.parse(code)
    root = tree.root_node
    routes: list[SASTRoute] = []
    hypotheses: list[SASTHypothesis] = []

    for node in _walk(root):
        if node.type != "call_expression":
            continue
        func = node.child_by_field_name("function")
        args_node = node.child_by_field_name("arguments")
        if func is None or args_node is None:
            continue
        if func.type == "identifier":
            simple_name = _text(func, code)
            if simple_name == "fetch" and _looks_dynamic(
                args_node, code, param_hints=("req.", "query", "param")
            ):
                hypotheses.append(
                    _hypothesis(
                        category="SSRF_SINK",
                        confidence="MEDIUM",
                        file_path=file_path,
                        node=node,
                        code=code,
                        hint="Outbound fetch with dynamic URL; verify SSRF protection.",
                    )
                )
            elif simple_name in {"eval", "deserialize", "unserialize"}:
                hypotheses.append(
                    _hypothesis(
                        category="DESERIALIZATION",
                        confidence="MEDIUM",
                        file_path=file_path,
                        node=node,
                        code=code,
                        hint="Dynamic evaluation/deserialization; verify whether input is attacker controlled.",
                    )
                )
            continue
        if func.type != "member_expression":
            continue
        prop = func.child_by_field_name("property")
        obj = func.child_by_field_name("object")
        prop_name = _text(prop, code) if prop is not None else ""
        obj_name = _text(obj, code) if obj is not None else ""
        args = list(args_node.named_children)
        args_text = _text(args_node, code)
        if prop_name in _TS_ROUTE_METHODS and args:
            path_value = _string_literal_value(args[0], code)
            if path_value is not None and path_value.startswith("/"):
                route_method = "GET" if prop_name == "all" else prop_name.upper()
                rest = ",".join(_text(a, code) for a in args[1:])
                handler_node = args[-1] if len(args) > 1 else args[0]
                requires_auth = _has_auth(rest, _TS_AUTH_HINTS)
                route = SASTRoute(
                    framework="express" if obj_name not in {"api"} else "nextjs",
                    http_method=route_method,
                    route_path=path_value,
                    handler=_snippet(_text(handler_node, code), 80),
                    requires_auth=requires_auth,
                    file_path=file_path,
                    start_line=_line(node)[0],
                    end_line=_line(node)[1],
                )
                routes.append(route)
                missing = _missing_auth_hypothesis(route, node=node, code=code)
                if missing is not None:
                    hypotheses.append(missing)
                if _SUSPICIOUS_PATH_RE.search(path_value):
                    hypotheses.append(
                        _hypothesis(
                            category="HIDDEN_ROUTE",
                            confidence="MEDIUM",
                            file_path=file_path,
                            node=node,
                            code=code,
                            hint=f"Suspicious route {route_method} {path_value}; probe it directly.",
                            http_method=route_method,
                            route_path=path_value,
                        )
                    )
                continue
        if prop_name in {"query", "execute", "raw"}:
            if _SQL_KEYWORD_RE.search(args_text) and (
                "+" in args_text or "${" in args_text or "concat" in args_text
            ):
                hypotheses.append(
                    _hypothesis(
                        category="SQLI_SINK",
                        confidence="HIGH",
                        file_path=file_path,
                        node=node,
                        code=code,
                        hint="SQL built from template/concatenation; test quote/boolean payloads.",
                    )
                )
        elif (
            prop_name in {"fetch", "get", "post"}
            and obj_name in {"axios", "http", "https"}
            or prop_name == "fetch"
        ):
            if args and _looks_dynamic(
                args[0], code, param_hints=("req.query", "req.params", "req.body", "query", "param")
            ):
                hypotheses.append(
                    _hypothesis(
                        category="SSRF_SINK",
                        confidence="MEDIUM",
                        file_path=file_path,
                        node=node,
                        code=code,
                        hint="Outbound fetch with dynamic URL; verify SSRF protection.",
                    )
                )
        elif (
            prop_name in {"exec", "execSync", "spawn"}
            and obj_name in {"child_process", "cp"}
            or (obj_name == "child_process" and prop_name in {"exec", "execSync"})
        ):
            if _looks_dynamic(args_node, code, param_hints=("req.", "query", "param", "input")):
                hypotheses.append(
                    _hypothesis(
                        category="CMD_EXEC",
                        confidence="HIGH",
                        file_path=file_path,
                        node=node,
                        code=code,
                        hint="child_process call with dynamic input; test with a benign echo payload.",
                    )
                )
        elif func.type == "identifier" and _text(func, code) in {
            "eval",
            "deserialize",
            "unserialize",
        }:
            hypotheses.append(
                _hypothesis(
                    category="DESERIALIZATION",
                    confidence="MEDIUM",
                    file_path=file_path,
                    node=node,
                    code=code,
                    hint="Dynamic evaluation/deserialization; verify whether input is attacker controlled.",
                )
            )
    return _Extraction(routes=routes, hypotheses=hypotheses)
