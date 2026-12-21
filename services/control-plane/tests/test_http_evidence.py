"""HTTP response clue extraction and semantic request normalization tests."""

from __future__ import annotations

from app.engine.http_evidence import (
    BODY_EXCERPT_CHARS,
    extract_http_evidence,
    normalize_request_key,
    normalize_url,
)

HOME_TEMPLATE = (
    "<!DOCTYPE html><html><head><style>.x{color:red}</style>"
    '<script>window.SITE_CONFIG={"apiURL":"https://app.example/zcy-admin",'
    '"socketURL":"wss://app.example/ws"};</script>'
    '<script src="/assets/app.js"></script>'
    '<script src="/assets/vendor.js"></script>'
    '<link rel="stylesheet" href="/static/app.css">'
    "</head><body>"
    '<form action="/login" method="post"><input name="username"></form>'
    '<a href="/admin/dashboard">管理后台</a>'
    '<a href="#top">顶部</a>'
    '<a href="/logout">退出</a>'
    + ("<p>可见正文内容 security clue padding</p>" * 120)
    + "</body></html>"
)


def test_extract_http_evidence_prioritizes_clues_and_keeps_full_body_excerpt() -> None:
    headers = {
        "Server": "nginx/1.24",
        "Location": "/login?next=/zcy-admin",
        "Set-Cookie": ["sessionid=abc123; Path=/; HttpOnly", "route=node-2; Path=/"],
        "Content-Type": "text/html; charset=utf-8",
    }
    evidence = extract_http_evidence(HOME_TEMPLATE, headers)
    joined = "\n".join(evidence.clue_lines)

    assert "script src: /assets/app.js, /assets/vendor.js" in joined
    assert "内联配置" in joined and "apiURL" in joined
    assert "WebSocket: wss://app.example/ws" in joined
    assert "表单: POST /login" in joined
    assert "/admin/dashboard" in joined
    assert "Server: nginx/1.24" in joined
    assert "Location: /login?next=/zcy-admin" in joined
    assert "Set-Cookie: sessionid=abc123" in joined

    kinds = {(clue["kind"], clue["value"]) for clue in evidence.clues}
    assert ("js", "/assets/app.js") in kinds
    assert ("api_base", "https://app.example/zcy-admin") in kinds
    assert ("socket", "wss://app.example/ws") in kinds
    assert ("form", "POST /login") in kinds
    assert any(kind == "path" and "/admin/dashboard" in value for kind, value in kinds)

    assert len(evidence.body_excerpt) == BODY_EXCERPT_CHARS
    assert BODY_EXCERPT_CHARS >= 2000
    assert "可见正文内容" in evidence.body_excerpt


def test_normalize_url_treats_homepage_variants_as_equivalent() -> None:
    variants = [
        "https://target.example/",
        "https://target.example/index.html",
        "https://target.example/index.htm?_r=abc123",
        "https://TARGET.example:443/?_t=99&_=foo",
    ]
    normalized = {normalize_url(url) for url in variants}
    assert normalized == {"https://target.example/"}

    key = normalize_request_key("GET", "https://target.example/")
    assert normalize_request_key("GET", "https://target.example/index.html?_r=42") == key
    assert normalize_request_key("GET", "https://target.example/?_=timestamp") == key
    # Different method, auth header, body or meaningful query must stay distinct.
    assert normalize_request_key("POST", "https://target.example/") != key
    assert (
        normalize_request_key(
            "GET", "https://target.example/", headers={"Cookie": "sid=user-a"}
        )
        != key
    )
    assert (
        normalize_request_key("GET", "https://target.example/?id=1")
        != normalize_url("https://target.example/?id=1")
    )
    assert normalize_request_key("GET", "https://target.example/?id=1") != key
    assert normalize_request_key("GET", "https://target.example/?id=2") != (
        normalize_request_key("GET", "https://target.example/?id=1")
    )
