"""Tree-sitter extractors for Python and Go sources."""

from __future__ import annotations

import re

from tree_sitter import Parser

from app.sast.base import (
    _GO_AUTH_HINTS,
    _LANGUAGES,
    _PY_AUTH_HINTS,
    _PY_ROUTE_METHODS,
    _SQL_KEYWORD_RE,
    _SUSPICIOUS_PATH_RE,
    GO,
    PYTHON,
    _Extraction,
    _has_auth,
    _hypothesis,
    _line,
    _looks_dynamic,
    _missing_auth_hypothesis,
    _string_literal_value,
    _text,
    _walk,
)
from app.sast.models import SASTHypothesis, SASTRoute


def _extract_python(code: bytes, file_path: str) -> _Extraction:
    parser = Parser(_LANGUAGES[PYTHON])
    tree = parser.parse(code)
    root = tree.root_node
    routes: list[SASTRoute] = []
    hypotheses: list[SASTHypothesis] = []

    for node in _walk(root):
        if node.type != "decorated_definition":
            continue
        decorators = [child for child in node.named_children if child.type == "decorator"]
        definition = node.child_by_field_name("definition")
        if definition is None or definition.type != "function_definition":
            continue
        handler_node = definition.child_by_field_name("name")
        handler_name = _text(handler_node, code) if handler_node is not None else "<anonymous>"
        signature_text = _text(definition, code)
        requires_auth = _has_auth(signature_text, _PY_AUTH_HINTS) or any(
            _has_auth(_text(dec, code), _PY_AUTH_HINTS) for dec in decorators
        )
        for decorator in decorators:
            call = decorator.named_children[0] if decorator.named_children else None
            if call is None or call.type != "call":
                continue
            func = call.child_by_field_name("function")
            args_node = call.child_by_field_name("arguments")
            if func is None or args_node is None or func.type != "attribute":
                continue
            attr_node = func.child_by_field_name("attribute")
            attr = _text(attr_node, code) if attr_node is not None else ""
            attr_lower = attr.lower()
            if attr_lower not in _PY_ROUTE_METHODS and attr_lower != "route":
                continue
            path_value: str | None = None
            methods: list[str] = []
            arg_nodes = list(args_node.named_children)
            for index, arg in enumerate(arg_nodes):
                if index == 0 and arg.type in {"string", "concatenated_string"}:
                    path_value = _string_literal_value(arg, code)
                    continue
                if arg.type == "keyword_argument":
                    name_node = arg.child_by_field_name("name")
                    value_node = arg.child_by_field_name("value")
                    if name_node is None or value_node is None:
                        continue
                    if _text(name_node, code) == "methods":
                        for token in re.findall(r"[\"']([A-Za-z]+)[\"']", _text(value_node, code)):
                            methods.append(token.upper())
                elif arg.type == "list":
                    for element in arg.named_children:
                        value = _string_literal_value(element, code)
                        if value:
                            methods.append(value.upper())
            if path_value is None:
                continue
            if attr_lower == "route":
                route_methods = methods or ["GET"]
            else:
                route_methods = [attr.upper()]
            for route_method in route_methods:
                route = SASTRoute(
                    framework="fastapi" if attr_lower != "route" else "flask",
                    http_method=route_method,
                    route_path=path_value,
                    handler=handler_name,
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
        if node.type != "call":
            continue
        func = node.child_by_field_name("function")
        args_node = node.child_by_field_name("arguments")
        if func is None or args_node is None:
            continue
        func_text = _text(func, code).lower()
        args = list(args_node.named_children)
        args_text = _text(args_node, code)
        if func_text.endswith((".execute", ".executemany", ".raw", ".exec_driver_sql", ".query")):
            first = args[0] if args else args_node
            first_text = _text(first, code)
            if _SQL_KEYWORD_RE.search(first_text) and (
                _looks_dynamic(first, code) or "|" in first_text
            ):
                hypotheses.append(
                    _hypothesis(
                        category="SQLI_SINK",
                        confidence="HIGH" if _looks_dynamic(first, code) else "MEDIUM",
                        file_path=file_path,
                        node=node,
                        code=code,
                        hint="Raw SQL built from dynamic input; try quote/boolean payloads through the gateway.",
                    )
                )
        elif func_text in {
            "requests.get",
            "requests.post",
            "requests.request",
            "httpx.get",
            "httpx.post",
            "httpx.request",
        }:
            url_arg = (
                args[1]
                if func_text.endswith("request") and len(args) > 1
                else (args[0] if args else None)
            )
            if url_arg is not None and _looks_dynamic(
                url_arg, code, param_hints=("request.", "params", "query", "url")
            ):
                hypotheses.append(
                    _hypothesis(
                        category="SSRF_SINK",
                        confidence="MEDIUM",
                        file_path=file_path,
                        node=node,
                        code=code,
                        hint="Outbound HTTP client uses dynamic URL; test with an internal host.",
                    )
                )
        elif func_text in {
            "os.system",
            "os.popen",
            "subprocess.run",
            "subprocess.popen",
            "subprocess.call",
            "subprocess.check_output",
        }:
            if args and _looks_dynamic(
                args[0], code, param_hints=("request.", "param", "input", "cmd")
            ):
                hypotheses.append(
                    _hypothesis(
                        category="CMD_EXEC",
                        confidence="HIGH"
                        if ("shell=true" in args_text.lower() or func_text == "os.system")
                        else "MEDIUM",
                        file_path=file_path,
                        node=node,
                        code=code,
                        hint="Command execution reaches dynamic input; test with a benign echo payload first.",
                    )
                )
        elif func_text in {"pickle.loads", "yaml.load", "marshal.loads"} or func_text.endswith(
            ".load"
        ):
            if func_text in {"pickle.loads", "yaml.load", "marshal.loads"}:
                hypotheses.append(
                    _hypothesis(
                        category="DESERIALIZATION",
                        confidence="HIGH" if func_text != "yaml.load" else "MEDIUM",
                        file_path=file_path,
                        node=node,
                        code=code,
                        hint="Deserialization of untrusted data; verify whether input is attacker controlled.",
                    )
                )
    return _Extraction(routes=routes, hypotheses=hypotheses)


# ---------------------------------------------------------------------------
# Go (Gin / Echo / net/http)
# ---------------------------------------------------------------------------
_GO_ROUTE_METHODS = {
    "GET",
    "POST",
    "PUT",
    "DELETE",
    "PATCH",
    "HEAD",
    "OPTIONS",
    "Any",
    "Handle",
    "HandleFunc",
}


def _extract_go(code: bytes, file_path: str) -> _Extraction:
    parser = Parser(_LANGUAGES[GO])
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
        args = list(args_node.named_children)
        if func.type == "selector_expression":
            method_node = func.child_by_field_name("field")
            obj_node = func.child_by_field_name("operand")
            method = _text(method_node, code) if method_node is not None else ""
            obj = _text(obj_node, code) if obj_node is not None else ""
            if method in _GO_ROUTE_METHODS and args:
                path_value = _string_literal_value(args[0], code)
                if path_value is not None and path_value.startswith("/"):
                    route_method = "GET" if method in {"Handle", "HandleFunc"} else method.upper()
                    if route_method == "ANY":
                        route_method = "GET"
                    rest_text = ",".join(_text(a, code) for a in args[1:])
                    handler = _text(args[-1], code) if len(args) > 1 else ""
                    requires_auth = _has_auth(rest_text, _GO_AUTH_HINTS)
                    framework = "gin" if obj in {"r", "router", "g", "engine"} else "echo"
                    route = SASTRoute(
                        framework=framework,
                        http_method=route_method,
                        route_path=path_value,
                        handler=handler[:120],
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
            # Sinks: db.Query/Exec with concatenated SQL
            if method in {"Query", "QueryRow", "Exec", "Raw"}:
                args_text = _text(args_node, code)
                if _SQL_KEYWORD_RE.search(args_text) and (
                    "+" in args_text or "fmt.Sprintf" in args_text
                ):
                    hypotheses.append(
                        _hypothesis(
                            category="SQLI_SINK",
                            confidence="HIGH",
                            file_path=file_path,
                            node=node,
                            code=code,
                            hint="SQL query built with string concatenation; test quote/boolean payloads.",
                        )
                    )
            if obj in {"http"} and method in {"Get", "Post", "Head"} and args:
                if _looks_dynamic(args[0], code, param_hints=("param", "query", "input", "url")):
                    hypotheses.append(
                        _hypothesis(
                            category="SSRF_SINK",
                            confidence="MEDIUM",
                            file_path=file_path,
                            node=node,
                            code=code,
                            hint="http.Get/Post with dynamic URL; verify SSRF protection.",
                        )
                    )
            if obj in {"exec"} and method == "Command":
                if _looks_dynamic(args_node, code, param_hints=("param", "query", "input", "cmd")):
                    hypotheses.append(
                        _hypothesis(
                            category="CMD_EXEC",
                            confidence="HIGH",
                            file_path=file_path,
                            node=node,
                            code=code,
                            hint="exec.Command uses dynamic input; test with a benign echo payload.",
                        )
                    )
        elif func.type == "identifier" and _text(func, code) == "eval":
            hypotheses.append(
                _hypothesis(
                    category="DESERIALIZATION",
                    confidence="MEDIUM",
                    file_path=file_path,
                    node=node,
                    code=code,
                    hint="Dynamic evaluation call; verify whether input is attacker controlled.",
                )
            )
    return _Extraction(routes=routes, hypotheses=hypotheses)


# ---------------------------------------------------------------------------
# Java (Spring Boot annotations)
# ---------------------------------------------------------------------------
