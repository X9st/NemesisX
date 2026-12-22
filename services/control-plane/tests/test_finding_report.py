"""Vulnerability report prompt/structure validation tests (Chinese 5-section template)."""

from __future__ import annotations

import uuid
from typing import Any

from app.domain.enums import Severity
from app.domain.models.finding import Finding
from app.domain.services.finding_report import (
    REPORT_SECTIONS,
    build_finding_report_markdown,
    build_standard_finding_report,
    ensure_chinese_title,
    extract_report_sections,
    validate_finding_report,
)
from app.engine.prompt_templates import get_prompt

VALID_REPORT = """## 漏洞描述
订单查询接口存在 SQL 注入漏洞，参数 `id` 直接拼接进查询语句，可被攻击者利用读取数据库敏感数据。

## 前置条件
无需登录，攻击者可匿名访问目标接口。

## 复现步骤
1. 向订单查询接口发送以下请求。
2. 观察响应返回异常 SQL 信息或敏感数据。

```http
GET /api/orders/1%27 HTTP/1.1
Host: target.example
```

## 危害
攻击者可读取、篡改数据库中的业务数据，造成敏感信息泄露。

## 修复与建议
使用参数化查询，禁止字符串拼接 SQL。
"""


def test_verifier_and_strategist_prompts_enforce_chinese_five_section_report() -> None:
    verifier = get_prompt("verifier")
    assert verifier.version == "v2"
    for title in REPORT_SECTIONS:
        assert f"## {title}" in verifier.template
    assert "Simplified Chinese" in verifier.template
    assert "Burp Suite Repeater" in verifier.template
    assert "curl" in verifier.template
    assert "可运行脚本" in verifier.template or "runnable script" in verifier.template

    strategist = get_prompt("strategist")
    assert strategist.version == "v4"
    assert "Simplified Chinese" in strategist.template
    assert "五个" in strategist.template or "five-section" in strategist.template
    assert "漏洞报告" in strategist.template


def test_validate_finding_report_requires_chinese_and_five_sections() -> None:
    assert validate_finding_report("订单查询接口存在 SQL 注入", VALID_REPORT) == []

    missing = VALID_REPORT.replace("## 危害", "## 其他")
    issues = validate_finding_report("订单查询接口存在 SQL 注入", missing)
    assert any("缺少「危害」模块" in issue for issue in issues)

    english = VALID_REPORT.replace(
        "攻击者可读取、篡改数据库中的业务数据，造成敏感信息泄露。", "Data leak impact."
    )
    issues = validate_finding_report("订单查询接口存在 SQL 注入", english)
    assert any("危害" in issue and "简体中文" in issue for issue in issues)

    no_code = VALID_REPORT.replace("```http", "").replace("```", "")
    issues = validate_finding_report("订单查询接口存在 SQL 注入", no_code)
    assert any("复现步骤" in issue and "代码块" in issue for issue in issues)

    issues = validate_finding_report("SQL injection in orders", VALID_REPORT)
    assert any("标题" in issue for issue in issues)


def test_build_standard_report_repairs_english_verifier_output() -> None:
    bundle = build_standard_finding_report(
        title="Order detail IDOR leaks owner phone",
        vuln_class="IDOR",
        severity="HIGH",
        url="http://127.0.0.1:8000/api/v1/orders/10086?view=full",
        method="GET",
        headers={"Accept": "application/json", "Cookie": "sid=abc123"},
        body="",
        status_code=200,
        description_md="GET http://127.0.0.1:8000/api/v1/orders/10086 leaked owner phone",
        remediation_md="Enforce object ownership checks",
    )
    assert "越权" in bundle.title
    assert "IDOR" in bundle.title
    assert validate_finding_report(bundle.title, bundle.report_md) == []
    sections = extract_report_sections(bundle.report_md)
    assert set(sections) == set(REPORT_SECTIONS)
    steps = sections["复现步骤"]
    assert "```http" in steps
    assert "GET /api/v1/orders/10086?view=full HTTP/1.1" in steps
    assert "Cookie: sid=abc123" in steps
    assert "```bash" in steps
    assert "curl" in steps
    assert "http://127.0.0.1:8000/api/v1/orders/10086?view=full" in steps
    assert "对象访问" in (bundle.remediation_md or "") or "权限" in (bundle.remediation_md or "")


def test_build_standard_report_preserves_chinese_sections_but_appends_request() -> None:
    bundle = build_standard_finding_report(
        title="订单查询接口存在 SQL 注入",
        vuln_class="SQLI",
        severity="HIGH",
        url="http://target.example/api/orders",
        method="POST",
        headers={"Content-Type": "application/json"},
        body='{"id":1}',
        status_code=500,
        description_md=VALID_REPORT,
        remediation_md="使用参数化查询，禁止字符串拼接 SQL。",
    )
    assert bundle.title == "订单查询接口存在 SQL 注入"
    sections = extract_report_sections(bundle.report_md)
    assert "订单查询接口存在 SQL 注入漏洞" in sections["漏洞描述"]
    assert "POST /api/orders HTTP/1.1" in sections["复现步骤"]
    assert "Content-Type: application/json" in sections["复现步骤"]
    assert '{"id":1}' in sections["复现步骤"]
    assert "使用参数化查询" in sections["修复与建议"]


def test_build_finding_report_markdown_uses_evidence_request_for_legacy_finding() -> None:
    finding = Finding(
        id=uuid.uuid4(),
        workspace_id=uuid.uuid4(),
        engagement_id=uuid.uuid4(),
        asset_id=uuid.uuid4(),
        fingerprint="a" * 64,
        title="Order detail IDOR leaks owner phone",
        vuln_class="IDOR",
        severity=Severity.HIGH,
        description_md="GET /api/v1/orders/10086 leaked owner phone",
        remediation_md="Enforce ownership checks",
    )
    request: dict[str, Any] = {
        "method": "GET",
        "url": "http://target.example/api/v1/orders/10086",
        "headers": {"Authorization": "Bearer demo-token"},
        "body": "",
        "status_code": 200,
    }
    report = build_finding_report_markdown(finding, evidence_request=request)
    assert validate_finding_report("订单越权漏洞", report) == []
    assert "## 漏洞描述" in report
    assert "GET /api/v1/orders/10086 HTTP/1.1" in report
    assert "Authorization: Bearer demo-token" in report
    assert "curl" in report


def test_ensure_chinese_title_keeps_technical_identifier_inside_chinese() -> None:
    assert ensure_chinese_title("IDOR 越权读取订单", "IDOR", "http://target.example") == (
        "IDOR 越权读取订单"
    )
    fallback = ensure_chinese_title("SQL injection", "SQLI", "http://target.example/login")
    assert "target.example/login" in fallback
    assert "SQL 注入" in fallback
