"""Built-in preset security methodology skills seeded per workspace."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import SkillSourceType
from app.domain.models.extensions import Skill


@dataclass(frozen=True, slots=True)
class BuiltinSkillDef:
    """One out-of-the-box skill definition shipped with the control plane."""

    key: str
    name: str
    description: str
    tags: tuple[str, ...]
    content: str


BUILTIN_SKILLS: tuple[BuiltinSkillDef, ...] = (
    BuiltinSkillDef(
        key="web-recon-baseline",
        name="Web 攻击面测绘与信息收集",
        description="在仅信息收集模式下系统化开展子域、目录、指纹、JS 接口提取与资产结构化入库。",
        tags=("web-recon-baseline", "信息收集", "只读模式"),
        content="""# Web 攻击面测绘与信息收集

## 目标
在「仅信息收集」（READ_ONLY）模式下，系统化梳理目标暴露面，并将可复用的资产与线索结构化沉淀到资产库，不发送任何修改目标状态的请求。

## 执行步骤
1. 明确授权范围：从任务目标中提取种子域名、IP、端口与排除范围；任何范围外目标一律不探测。
2. 被动与基础信息收集：解析目标页面、响应头与 `robots.txt` / `sitemap.xml`，识别 Web 框架、中间件、CDN 与认证方式。
3. 子域与目录发现：围绕已授权主域整理候选子域与常见敏感路径；优先使用只读 GET / HEAD 请求，控制请求速率，避免目录爆破噪声。
4. JS 接口提取：下载公开 JS 资源，提取 API 路径、参数名、鉴权头、隐藏路由与第三方服务端点，形成接口清单。
5. 资产结构化入库：将域名、Web 应用、API 接口按 `type/host/port/tech/tag` 维度整理，标注来源、风险线索与待验证假设。
6. 收敛输出：总结高价值入口（登录、注册、订单、上传、管理后台、GraphQL 等）并标注后续验证优先级。

## 证据与判定
- 每个关键发现保留请求 URL、状态码、响应特征（标题、指纹、关键字段）与时间。
- 仅当观测到明确指纹或响应差异时才记为资产线索，避免把猜测当成结论。

## 注意事项
- 严格保持 READ_ONLY 模式，不发送 POST / PUT / PATCH / DELETE 等写入请求。
- 控制请求速率，避免造成拒绝服务或触发告警风暴；遇安全护栏网关拦截时记录原因并及时调整目标。""",
    ),
    BuiltinSkillDef(
        key="api-authz-audit",
        name="API 认证与越权专项排查",
        description="针对 REST / GraphQL 接口的水平与垂直越权（IDOR / BOLA）、JWT 缺陷与未授权访问的系统化验证。",
        tags=("api-authz-audit", "越权", "API 认证"),
        content="""# API 认证与越权专项排查

## 目标
针对 REST 与 GraphQL 接口，系统化验证水平越权（IDOR / BOLA）、垂直越权（BFLA）、JWT 缺陷与未授权访问，输出可复现的证据链。

## 执行步骤
1. 建立接口与角色矩阵：整理目标接口、HTTP 方法、参数位置（path / query / body / header）、对象标识与所需角色权限。
2. 认证基线：确认未携带凭证、过期 Token、篡改签名或算法的 JWT、伪造角色声明时的响应差异，识别认证缺失或校验不严。
3. 水平越权验证：使用同权限低权账号 A 的凭证访问账号 B 拥有的对象 ID，比较状态码、响应体字段与数据归属；覆盖数字 ID、UUID、批量接口与 GraphQL node / id 参数。
4. 垂直越权验证：以普通用户身份调用管理员接口或敏感操作，检查是否仅依赖前端隐藏或可伪造的角色声明。
5. GraphQL 专项：检查 introspection、字段级授权、批量别名字段越权与嵌套关联对象访问。
6. 证据收敛：对被判定为漏洞的接口记录请求方法、URL、凭证角色、关键请求头、响应片段与判定依据。

## 判定标准
- 水平越权：低权限账号能读取或操作不属于自己的资源，且响应包含对方数据或操作成功。
- 垂直越权：低权限账号成功调用高权限接口并产生实际数据变更或敏感信息返回。
- 未授权访问：移除凭证后仍返回非公开业务数据；公开缓存或静态资源不等同于未授权。

## 注意事项
- 仅在授权测试账号与范围内验证；涉及写入的验证需处于「允许漏洞验证」模式。
- 不批量遍历真实用户数据，选用最小 ID 样本并避免影响业务。""",
    ),
    BuiltinSkillDef(
        key="vuln-verify-workflow",
        name="常见高危漏洞严谨验证",
        description="规范 SQL 注入、SSRF、命令注入、文件读取等漏洞的无害化 PoC 验证与证据留存，减少误报。",
        tags=("vuln-verify-workflow", "漏洞验证", "证据链"),
        content="""# 常见高危漏洞严谨验证

## 目标
对 SQL 注入、SSRF、命令注入、任意文件读取等高风险假设进行无害化 PoC 验证，降低误报并保留可回溯证据。

## 通用原则
- 先假设后验证：每个结论必须同时具备「可控输入」「可观测结果」「排除替代解释」三要素。
- 最小化影响：使用时间盲注短延时、回显标记、元数据回连受控地址或读取无害文件（如 `/etc/hostname`），禁止破坏性载荷与数据外泄。
- 证据留存：记录原始请求、状态码、响应差异、校验和与复现步骤。

## 分类验证要点
1. SQL 注入：对比布尔真 / 假条件响应差异，或使用短时间延迟与数据库版本、当前库名的只读表达式确认；避免 UNION 拖库与堆叠写入。
2. SSRF：使用受控回连地址或白名单内可达服务验证解析与请求能力；检查重定向、DNS 重绑定与云元数据地址拦截，不访问 `169.254.169.254`。
3. 命令注入：优先使用无副作用的时间延迟或回显标记验证，避免写入文件或反弹 Shell；验证前确认参数确实进入命令拼接上下文。
4. 任意文件读取：使用无敏感内容的系统文件（`/etc/hostname` 等）证明路径穿越可达，避免读取凭证与业务数据。

## 误报排除
- 区分 WAF 自定义错误页、缓存响应与真实漏洞；对比基准请求，确认差异由注入参数引起。
- 控制变量复测，至少一种替代载荷或路径交叉印证后才判定为确认漏洞。""",
    ),
    BuiltinSkillDef(
        key="sast-triage-guide",
        name="源码风险线索复核",
        description="结合源码上下文研判 SAST 线索、构造最小复现请求并验证可达性。",
        tags=("sast-triage-guide", "SAST", "源码复核"),
        content="""# 源码风险线索复核

## 目标
结合源码上下文研判 SAST 提取的路由、鉴权与危险 Sink 线索，构造最小复现请求并验证可达性，降低静态分析误报。

## 执行步骤
1. 线索定位：读取 SAST 假设中的文件、函数与 Sink 位置，确认输入来源（请求参数、Header、Cookie、消息队列等）与数据流路径。
2. 鉴权与路由上下文：核实目标路由是否真实注册、是否经过认证与对象级授权中间件、是否存在前置网关或特征开关。
3. 过滤与转义分析：检查 Sink 前是否有参数化查询、白名单校验、编码转义或沙箱隔离；区分真实危险调用与被过滤的伪 Sink。
4. 最小复现构造：基于路由参数生成单次只读或无害化验证请求，优先使用回显标记或时间差异确认可达性，并复用同一会话与上下文。
5. 结论回写：将验证结果关联到 SAST 线索与资产，记录可达路径、触发参数、证据摘要；不可达或已过滤线索标记误报理由。

## 注意事项
- 源码线索仅作为假设，不作为漏洞结论；必须在运行态或确定性复测中验证。
- 保持与任务操作模式一致：READ_ONLY 下仅构造只读验证请求，写入型 PoC 必须切换到允许漏洞验证模式并在授权范围内执行。""",
    ),
)

BUILTIN_SKILL_NAMES: tuple[str, ...] = tuple(item.name for item in BUILTIN_SKILLS)


async def ensure_builtin_skills(session: AsyncSession, workspace_id: uuid.UUID) -> list[Skill]:
    """Ensure every built-in skill row exists for ``workspace_id`` (idempotent)."""
    rows = list(
        (
            await session.execute(
                select(Skill).where(
                    Skill.workspace_id == workspace_id,
                    Skill.source_type == SkillSourceType.BUILTIN,
                    Skill.deleted_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    existing_names = {row.name for row in rows}
    created = False
    for definition in BUILTIN_SKILLS:
        if definition.name in existing_names:
            continue
        row = Skill(
            workspace_id=workspace_id,
            name=definition.name,
            description=definition.description,
            content=definition.content,
            tags=list(definition.tags),
            source_type=SkillSourceType.BUILTIN,
            is_enabled=True,
        )
        session.add(row)
        rows.append(row)
        created = True
    if created:
        await session.flush()
    return rows
