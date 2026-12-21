"""Standardized Simplified Chinese vulnerability report builder and validator.

Every finding produced by the Verifier (and any finding written through
``upsert_finding``) must carry a Simplified Chinese title and a five-section
Markdown report covering:

1. 漏洞描述 2. 前置条件 3. 复现步骤 4. 危害 5. 修复与建议

The report builder is deterministic: when the LLM reply is missing sections,
uses English prose, or omits a copyable Burp/curl request, it repairs the data
from the real triggering HTTP request before persistence/export.
"""

from __future__ import annotations

import json
import re
import shlex
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from app.domain.models.finding import Finding

REPORT_SECTIONS: tuple[str, ...] = (
    "漏洞描述",
    "前置条件",
    "复现步骤",
    "危害",
    "修复与建议",
)

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_SECTION_RE = re.compile(
    r"(?m)^\s{0,3}#{1,6}\s*(?:\d+[.、]\s*)?"
    r"(漏洞描述|前置条件|复现步骤|危害|修复与建议)\s*$"
)
_FENCE_RE = re.compile(r"```[\s\S]*?```")
_URL_RE = re.compile(r"https?://[^\s\"'<>，。；;、,)\]]+")

_VULN_CLASS_ZH: dict[str, str] = {
    "SQLI": "SQL 注入",
    "SQL_INJECTION": "SQL 注入",
    "IDOR": "越权访问（IDOR）",
    "SSRF": "服务端请求伪造（SSRF）",
    "XSS": "跨站脚本（XSS）",
    "AUTH_BYPASS": "身份认证绕过",
    "RCE": "远程命令执行",
    "COMMAND_INJECTION": "命令注入",
    "PATH_TRAVERSAL": "路径遍历",
    "LFI": "本地文件包含",
    "CSRF": "跨站请求伪造",
    "INFO_DISCLOSURE": "信息泄露",
    "SENSITIVE_DATA_EXPOSURE": "敏感数据泄露",
    "FILE_UPLOAD": "任意文件上传",
    "UNCLASSIFIED": "安全",
}

_REMEDIATION_HINTS: tuple[tuple[tuple[str, ...], str], ...] = (
    (
        ("SQL", "INJECTION"),
        "使用参数化查询或预编译语句，禁止将用户输入直接拼接进 SQL；对数据库账号实施最小权限，"
        "关闭详细错误回显并补充输入校验与回归测试。",
    ),
    (
        ("IDOR", "AUTH", "ACCESS", "PRIVILEGE"),
        "在服务端对每次对象访问执行归属校验与最小权限校验，禁止仅依赖前端或 URL 中的对象标识"
        "判断权限；统一接入鉴权中间件并补充越权测试用例。",
    ),
    (
        ("SSRF",),
        "对用户可控的 URL 实施严格白名单校验，禁止访问内网与元数据地址，并在独立网络区域发起"
        "出站请求、限制协议与重定向。",
    ),
    (
        ("XSS",),
        "对输出内容按上下文进行转义或使用安全模板引擎，启用严格 CSP，避免将不可信输入写入 "
        "innerHTML 等危险位置。",
    ),
    (
        ("RCE", "COMMAND", "UPLOAD"),
        "禁止执行用户可控的命令或上传可执行文件；对必须开放的接口实施白名单校验、隔离执行环境"
        "并限制文件类型与存储路径。",
    ),
    (
        ("TRAVERSAL", "LFI", "FILE"),
        "对文件路径参数进行规范化与白名单校验，拒绝包含 ../ 的路径并限制应用进程可访问的目录。",
    ),
)

_IMPACT_HINTS: tuple[tuple[tuple[str, ...], str], ...] = (
    (
        ("SQL", "INJECTION"),
        "攻击者可读取、篡改甚至删除数据库中的业务数据，严重时可进一步获取服务器权限。",
    ),
    (
        ("IDOR", "AUTH", "ACCESS", "PRIVILEGE"),
        "攻击者可越权访问或操作其他用户的敏感数据与业务功能，造成数据泄露和业务越权风险。",
    ),
    (
        ("SSRF",),
        "攻击者可借助服务器发起内网探测与访问，可能读取云元数据或横向渗透内部系统。",
    ),
    (
        ("XSS",),
        "攻击者可在受害者浏览器中执行恶意脚本，窃取会话凭证或仿冒用户执行敏感操作。",
    ),
    (
        ("RCE", "COMMAND"),
        "攻击者可直接在目标服务器上执行系统命令，完全控制主机并窃取或破坏业务数据。",
    ),
    (
        ("DISCLOSURE", "EXPOSURE", "LEAK"),
        "攻击者可获取本应受保护的敏感信息，为后续撞库、越权访问或横向攻击提供条件。",
    ),
)

_DEFAULT_REMEDIATION = (
    "对相关接口实施严格的服务端鉴权、输入校验与最小权限控制，避免向客户端暴露敏感字段，"
    "并补充自动化回归测试与安全监控告警。"
)
_DEFAULT_IMPACT = (
    "攻击者可利用该漏洞获取未授权的数据或功能访问权限，可能导致敏感信息泄露、业务数据被篡改"
    "或系统完整性受损，并为进一步攻击提供入口。"
)


@dataclass(slots=True)
class FindingReportBundle:
    """Normalized finding fields ready for persistence or export."""

    title: str
    report_md: str
    remediation_md: str


def has_chinese(text: str | None) -> bool:
    return bool(text and _CJK_RE.search(text))


def extract_report_sections(report_md: str | None) -> dict[str, str]:
    """Split Markdown into the five standard sections (accepts # .. ######)."""
    if not report_md:
        return {}
    matches = list(_SECTION_RE.finditer(report_md))
    sections: dict[str, str] = {}
    for index, match in enumerate(matches):
        title = match.group(1)
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(report_md)
        body = report_md[start:end].strip()
        if title not in sections or (body and not sections[title]):
            sections[title] = body
    return sections


def validate_finding_report(title: str | None, report_md: str | None) -> list[str]:
    """Return structural/Chinese-language issues; empty list means compliant."""
    issues: list[str] = []
    if not has_chinese(title):
        issues.append("漏洞标题未使用简体中文")
    if not report_md or not report_md.strip():
        issues.append("漏洞报告正文为空")
        return issues
    sections = extract_report_sections(report_md)
    for name in REPORT_SECTIONS:
        body = sections.get(name)
        if body is None:
            issues.append(f"缺少「{name}」模块")
            continue
        if not body.strip():
            issues.append(f"「{name}」模块内容为空")
            continue
        if not has_chinese(body):
            issues.append(f"「{name}」模块未使用简体中文")
    steps = sections.get("复现步骤", "")
    if steps.strip() and not _FENCE_RE.search(steps):
        issues.append("「复现步骤」缺少可复制的请求包、命令或脚本代码块")
    return issues


def ensure_chinese_title(title: str | None, vuln_class: str | None, url: str | None) -> str:
    raw = (title or "").strip()
    if has_chinese(raw):
        return raw[:300]
    label = _vuln_class_label(vuln_class)
    target = _target_label(url)
    return f"{target} 存在{label}漏洞"[:300]


def _vuln_class_label(vuln_class: str | None) -> str:
    key = (vuln_class or "").strip().upper()
    if key in _VULN_CLASS_ZH:
        return _VULN_CLASS_ZH[key]
    if has_chinese(key):
        return key
    if key:
        return f"{key} 类型"
    return "安全"


def _target_label(url: str | None) -> str:
    raw = (url or "").strip()
    if not raw:
        return "目标系统"
    parsed = urlsplit(raw)
    if parsed.netloc:
        path = parsed.path if parsed.path and parsed.path != "/" else ""
        return f"{parsed.netloc}{path}"[:120]
    return raw[:120]


def _hint_for(mapping: tuple[tuple[tuple[str, ...], str], ...], key: str, default: str) -> str:
    upper = key.upper()
    for tokens, text in mapping:
        if any(token in upper for token in tokens):
            return text
    return default


def extract_url_from_text(*texts: str | None) -> str:
    for text in texts:
        match = _URL_RE.search(text or "")
        if match:
            return match.group(0).rstrip(".,;")
    return ""


def request_from_capsule_meta(
    meta: Mapping[str, Any] | None,
) -> dict[str, Any] | None:
    """Normalize an EvidenceCapsule summary_meta into a replayable request."""
    if not isinstance(meta, Mapping):
        return None
    request = meta.get("request")
    if not isinstance(request, Mapping):
        return None
    return normalize_request_payload(
        {
            "method": request.get("method"),
            "url": request.get("url"),
            "headers": request.get("headers"),
            "body": request.get("body"),
            "status_code": meta.get("status_code"),
            "evidence_sha256": meta.get("evidence_sha256"),
        }
    )


def normalize_request_payload(request: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(request, Mapping):
        return None
    url = str(request.get("url") or "").strip()
    if not url:
        return None
    method = str(request.get("method") or "GET").strip().upper() or "GET"
    raw_headers = request.get("headers")
    headers: dict[str, str] = {}
    if isinstance(raw_headers, Mapping):
        for key, value in raw_headers.items():
            name = str(key).strip()
            if name:
                headers[name] = "" if value is None else str(value)
    raw_body = request.get("body")
    if raw_body is None:
        body = ""
    elif isinstance(raw_body, str):
        body = raw_body
    else:
        body = json.dumps(raw_body, ensure_ascii=False)
    status_code: int | None = None
    raw_status = request.get("status_code")
    if isinstance(raw_status, (int, float)) and not isinstance(raw_status, bool):
        status_code = int(raw_status)
    elif isinstance(raw_status, str) and raw_status.strip().isdigit():
        status_code = int(raw_status.strip())
    evidence_sha = request.get("evidence_sha256")
    return {
        "method": method,
        "url": url,
        "headers": headers,
        "body": body,
        "status_code": status_code,
        "evidence_sha256": str(evidence_sha) if evidence_sha else None,
    }


def build_verifier_observations(
    tool_name: str,
    arguments: Mapping[str, Any],
    result: Mapping[str, Any],
) -> dict[str, Any]:
    """Assemble the evidence/request context passed to the Verifier prompt."""
    headers = arguments.get("headers") if isinstance(arguments.get("headers"), Mapping) else {}
    body = arguments.get("body")
    return {
        "tool": tool_name,
        "url": str(result.get("url") or arguments.get("url") or ""),
        "method": str(result.get("method") or arguments.get("method") or "GET").upper(),
        "headers": dict(headers) if isinstance(headers, Mapping) else {},
        "request_body": "" if body is None else (body if isinstance(body, str) else str(body)),
        "status_code": result.get("status_code", 0),
        "blocked": result.get("blocked", False),
        "evidence_sha256": result.get("evidence_sha256"),
        "body_excerpt": result.get("body", ""),
        "notes": json.dumps(dict(arguments), ensure_ascii=False)[:400],
    }


def extract_request_payload(
    result: Mapping[str, Any], arguments: Mapping[str, Any]
) -> dict[str, Any] | None:
    """Build the replayable request from the real tool call arguments/result."""
    url = str(result.get("url") or arguments.get("url") or "").strip()
    method = str(result.get("method") or arguments.get("method") or "GET").upper()
    headers = arguments.get("headers") if isinstance(arguments.get("headers"), Mapping) else {}
    body = arguments.get("body")
    return normalize_request_payload(
        {
            "method": method,
            "url": url,
            "headers": headers,
            "body": body,
            "status_code": result.get("status_code"),
            "evidence_sha256": result.get("evidence_sha256"),
        }
    )


def build_raw_http_request(
    method: str,
    url: str,
    headers: Mapping[str, Any] | None = None,
    body: str | None = None,
) -> str:
    parsed = urlsplit(url)
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    host = parsed.netloc
    lines = [f"{method.upper()} {path} HTTP/1.1"]
    if host:
        lines.append(f"Host: {host}")
    seen = {"host"} if host else set()
    for key, value in (headers or {}).items():
        name = str(key).strip()
        if not name or name.lower() in {"host", "content-length"} or name.lower() in seen:
            continue
        seen.add(name.lower())
        lines.append(f"{name}: {value}")
    lines.append("")
    if body:
        lines.append(str(body))
    return "\n".join(lines).rstrip("\n")


def build_curl_command(
    method: str,
    url: str,
    headers: Mapping[str, Any] | None = None,
    body: str | None = None,
) -> str:
    parts = ["curl", "-sS", "-X", method.upper(), shlex.quote(url)]
    for key, value in (headers or {}).items():
        name = str(key).strip()
        if not name or name.lower() in {"host", "content-length"}:
            continue
        parts.extend(["-H", shlex.quote(f"{name}: {value}")])
    if body:
        parts.extend(["--data-raw", shlex.quote(str(body))])
    return " ".join(parts)


def _chinese_or_empty(value: str | None) -> str:
    text = (value or "").strip()
    return text if has_chinese(text) else ""


def _remediation_input(
    sections: Mapping[str, str], remediation_md: str | None
) -> str:
    provided = _chinese_or_empty(sections.get("修复与建议"))
    if provided:
        return provided
    raw = (remediation_md or "").strip()
    if raw:
        extracted = extract_report_sections(raw).get("修复与建议", "")
        if extracted:
            return _chinese_or_empty(extracted)
        if has_chinese(raw):
            return raw
    return ""


def build_standard_finding_report(
    *,
    title: str | None,
    vuln_class: str | None,
    severity: str | None = "MEDIUM",
    url: str | None = None,
    method: str | None = "GET",
    headers: Mapping[str, Any] | None = None,
    body: str | None = None,
    status_code: int | None = None,
    description_md: str | None = None,
    remediation_md: str | None = None,
) -> FindingReportBundle:
    """Build a deterministic, Simplified Chinese five-section report."""
    target_url = (url or "").strip() or extract_url_from_text(description_md, remediation_md)
    request_url = target_url or "http://target.local/"
    method_upper = (method or "GET").strip().upper() or "GET"
    sections = extract_report_sections(description_md)
    header_map = dict(headers or {})
    has_auth_header = any(
        key.lower() in {"cookie", "authorization", "x-auth-token", "x-api-key"}
        for key in header_map
    )
    label = _vuln_class_label(vuln_class)

    description = _chinese_or_empty(sections.get("漏洞描述"))
    if not description:
        title_text = ensure_chinese_title(title, vuln_class, request_url)
        description = (
            f"在 `{request_url}` 发现「{label}」漏洞：{title_text}。"
            "该问题由服务端未对请求参数、身份或访问对象进行充分校验导致，攻击者可结合当前业务上下文"
            "直接触发异常响应，并可能进一步扩大影响范围。"
        )

    precondition = _chinese_or_empty(sections.get("前置条件"))
    if not precondition:
        precondition = (
            "需要具备有效的登录会话或认证凭据（复现请求中已携带对应 Cookie/Authorization 请求头）。"
            if has_auth_header
            else "无需登录，攻击者可匿名访问目标接口；仅需能够通过网络访问目标地址。"
        )

    provided_steps = _chinese_or_empty(sections.get("复现步骤"))
    status_text = str(status_code) if status_code else "预期状态码"
    fallback_steps = (
        f"1. 使用浏览器或 HTTP 客户端向 `{request_url}` 发起 `{method_upper}` 请求。\n"
        f"2. 按下方请求包或命令构造完整请求，确认响应状态码为 `{status_text}` "
        "且返回体包含预期敏感字段或异常数据。\n"
        "3. 使用低权限账号或匿名身份重复上述请求，对比正常响应，确认漏洞可稳定复现。"
    )
    raw_http = build_raw_http_request(method_upper, request_url, header_map, body)
    curl_cmd = build_curl_command(method_upper, request_url, header_map, body)
    request_blocks = (
        "### 原始 HTTP 请求包（可直接复制到 Burp Suite Repeater）\n"
        f"```http\n{raw_http}\n```\n\n"
        "### curl 验证命令\n"
        f"```bash\n{curl_cmd}\n```"
    )
    steps = "\n\n".join(part for part in (provided_steps or fallback_steps, request_blocks) if part)

    impact = _chinese_or_empty(sections.get("危害"))
    if not impact:
        impact = _hint_for(_IMPACT_HINTS, str(vuln_class or ""), _DEFAULT_IMPACT)

    remediation = _remediation_input(sections, remediation_md)
    if not remediation:
        remediation = _hint_for(_REMEDIATION_HINTS, str(vuln_class or ""), _DEFAULT_REMEDIATION)

    report_md = "\n\n".join(
        [
            f"## 漏洞描述\n{description}",
            f"## 前置条件\n{precondition}",
            f"## 复现步骤\n{steps}",
            f"## 危害\n{impact}",
            f"## 修复与建议\n{remediation}",
        ]
    )
    return FindingReportBundle(
        title=ensure_chinese_title(title, vuln_class, target_url),
        report_md=report_md,
        remediation_md=remediation,
    )


def build_report_bundle_from_verifier(
    verifier: Mapping[str, Any],
    *,
    vuln_class: str,
    severity: str,
    result: Mapping[str, Any],
    arguments: Mapping[str, Any],
) -> tuple[str, FindingReportBundle]:
    """Normalize Verifier output into a compliant report plus real trigger URL."""
    request_payload = extract_request_payload(result, arguments)
    url = (
        str(request_payload["url"])
        if request_payload is not None and request_payload.get("url")
        else str(result.get("url") or arguments.get("url") or "")
    )
    description = verifier.get("description_md")
    remediation = verifier.get("remediation_md")
    title = verifier.get("title")
    bundle = build_standard_finding_report(
        title=title if isinstance(title, str) else None,
        vuln_class=vuln_class,
        severity=severity,
        url=url,
        method=str(
            request_payload["method"]
            if request_payload is not None
            else arguments.get("method") or "GET"
        ),
        headers=request_payload["headers"] if request_payload is not None else None,
        body=request_payload["body"] if request_payload is not None else None,
        status_code=(
            request_payload.get("status_code")
            if request_payload is not None
            else result.get("status_code")
        ),
        description_md=description if isinstance(description, str) else None,
        remediation_md=remediation if isinstance(remediation, str) else None,
    )
    return url, bundle


def build_finding_report_markdown(
    finding: Finding,
    *,
    evidence_request: Mapping[str, Any] | None = None,
) -> str:
    """Compose the canonical report for API serialization and archive export."""
    existing = finding.description_md
    if existing and not validate_finding_report(finding.title, existing):
        return existing
    request = normalize_request_payload(evidence_request)
    bundle = build_standard_finding_report(
        title=finding.title,
        vuln_class=finding.vuln_class,
        severity=finding.severity.value if finding.severity else "MEDIUM",
        url=request["url"] if request else None,
        method=request["method"] if request else "GET",
        headers=request["headers"] if request else None,
        body=request["body"] if request else None,
        status_code=request.get("status_code") if request else None,
        description_md=finding.description_md,
        remediation_md=finding.remediation_md,
    )
    return bundle.report_md
