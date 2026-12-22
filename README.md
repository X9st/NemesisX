<div align="center">
  <img src="web/src/assets/nemesisx-logo.png" alt="NemesisX" width="112" />
  <h1>NemesisX</h1>
  <p><strong>人机协同的自动化渗透测试与漏洞生命周期管理平台</strong></p>
  <p>让每一次授权安全评估，都拥有可回溯、可干预、可复测的完整证据链。</p>

  <p>
    <img alt="Python 3.12" src="https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white" />
    <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-0.115-009688?style=flat-square&logo=fastapi&logoColor=white" />
    <img alt="Go 1.23" src="https://img.shields.io/badge/Go-1.23-00ADD8?style=flat-square&logo=go&logoColor=white" />
    <img alt="React 19" src="https://img.shields.io/badge/React-19-61DAFB?style=flat-square&logo=react&logoColor=0B1F2A" />
    <img alt="Vite 6" src="https://img.shields.io/badge/Vite-6-646CFF?style=flat-square&logo=vite&logoColor=white" />
    <img alt="Tailwind CSS 4" src="https://img.shields.io/badge/Tailwind_CSS-4-06B6D4?style=flat-square&logo=tailwindcss&logoColor=white" />
    <img alt="PostgreSQL 16 + pgvector" src="https://img.shields.io/badge/PostgreSQL_16-pgvector-4169E1?style=flat-square&logo=postgresql&logoColor=white" />
    <img alt="NATS JetStream" src="https://img.shields.io/badge/NATS-JetStream-27AAE1?style=flat-square" />
    <img alt="Docker Compose" src="https://img.shields.io/badge/Docker_Compose-Ready-2496ED?style=flat-square&logo=docker&logoColor=white" />
  </p>

  <p>
    <a href="#界面预览">界面预览</a> ·
    <a href="#核心能力">核心能力</a> ·
    <a href="#外部扩展能力">外部扩展能力</a> ·
    <a href="#架构总览">架构总览</a> ·
    <a href="#快速开始">快速开始</a> ·
    <a href="#安全设计">安全设计</a> ·
    <a href="#文档">文档</a>
  </p>
</div>

---

NemesisX 面向企业安全团队与授权渗透场景。系统由 **控制面（Python 3.12 / FastAPI）+ 扫描节点（Go 单二进制）+ 安全 IDE 工作台（React）** 三层构成：Agent 负责规划与推理，确定性安全护栏负责约束每一个出站请求，人类操作者随时可以在工作台里对话指挥、暂停、回滚分支与复核证据。

从资产梳理、任务规划、授权范围内的安全验证，到漏洞确认、证据留痕与 0-Token 复测回归，全流程运行在显式授权的资产范围（Scope）之内，默认拒绝、作用域外流量在网关层确定性拦截。

> **设计原则**
> 默认拒绝的授权边界 · 每一步可回溯的证据链 · 随时可介入的人机协同 · 0-Token 可回归的复测闭环

- 完整设计文档见 [`docs/`](./docs)，工程规范见 [`CLAUDE.md`](./CLAUDE.md)，当前进度见 [`PROJECT_STATE.md`](./PROJECT_STATE.md)。

---

## 界面预览

<img src="docs/assets/workbench.png" alt="NemesisX 安全 IDE 工作台" width="100%" />

<p align="center"><sub>安全 IDE 工作台 · 执行大纲 / 对话流 / 拓扑画布 / 任务指挥输入框 / 漏洞报告与节点详情</sub></p>

<table>
  <tr>
    <td width="50%"><img src="docs/assets/engagements.png" alt="渗透任务列表" width="100%" /></td>
    <td width="50%"><img src="docs/assets/delete-dialog.png" alt="删除确认与关联数据清理" width="100%" /></td>
  </tr>
  <tr>
    <td align="center"><sub>渗透任务列表 · 单卡片工具栏、漏洞等级汇总、Token 三段式用量与图标操作列</sub></td>
    <td align="center"><sub>删除确认 · 磨砂遮罩与可选择的关联数据清理</sub></td>
  </tr>
</table>

---

## 核心能力

| 板块 | 能力 |
| --- | --- |
| **人机协同 Agent 编排** | Strategist / Operator / Verifier / Compactor / SideQuestion 五类角色协同，基于检查点状态机推进任务；支持 **Planner → Workers → Planner 多轮波次规划**、结构化目标与约束、任务级 ALLOW / DENY 范围规则、动态测绘入范围与规则变更自动唤醒、预算刹车、停滞检测、分支回溯与人工指令注入 |
| **安全 IDE 工作台** | 可折叠执行大纲、对话流与拓扑画布双视图、工具调用折叠卡片、底部任务指挥输入框、实时 HTTP 流量与重放、沙箱终端、节点详情与分支 Fork；任务详情抽屉内置「目标与约束」管理面板 |
| **多模型路由池** | 兼容 OpenAI / Anthropic / Gemini / Ollama，三档能力分级、失败重试、熔断降级、按角色权重选路与调用审计；统一解析各厂商 Prompt Cache 命中并全站按「入 · 缓 · 出」三段式展示 Token 用量 |
| **经验记忆（RAG）** | 漏洞确认后自动脱敏提炼经验，pgvector 语义检索相似历史策略并注入规划阶段 |
| **源码风险线索（SAST）** | Tree-sitter 解析 Python / Go / Java / TypeScript，提取路由、鉴权拓扑与危险 Sink，生成初始假设 |
| **安全护栏网关** | Go 节点内置本地 MITM 网关：作用域强制、操作模式（只读 / 主动验证）、熔断限速、WAF 指纹识别与确定性拦截 |
| **隔离执行沙箱** | Docker / Podman 驱动，代理强制指向安全护栏，CPU / 内存 / PID / 只读根文件系统 / TTL 限制 |
| **外部扩展能力** | 技能库（4 套系统预置默认技能升级为四阶段实战 SOP 并随启动平滑同步，支持启停与复制为自定义；Markdown / ZIP 技能包导入，YAML Frontmatter 解析，任务级挂载并按结构注入规划/执行提示词，含调用次数与最近使用统计）；MCP 服务（Streamable HTTP / SSE，工具同步缓存、SSRF 白名单、`mcp.*` 动态工具桥接）；自定义沙箱工具（JSON Schema + argv 命令模板，READ_ONLY 模式下自动屏蔽主动型工具） |
| **0-Token 复测脚本** | 漏洞确认后编译为 NemesisX YAML 复测脚本并确定性回放，三态判定 `STILL_VULNERABLE` / `FIXED` / `INCONCLUSIVE`，必要时回退 AI 自适应验证 |
| **证据与任务包** | 原始 HTTP 流量封装为证据胶囊存入 S3 / MinIO；支持脱敏 `.nmx` 任务包导出与跨工作空间恢复（SHA-256 清单、路径白名单、UUID 重映射） |
| **实时事件流** | 内存 / NATS JetStream 事件总线，SSE 断点续传（`Last-Event-ID`），驱动工作台实时视图与通知自动广播 |
| **协作与治理** | 多工作空间租户隔离、RBAC 权限矩阵、AES-256-GCM 凭证库、不可篡改审计日志、六通道通知（飞书 / 钉钉 / 企业微信 / Slack / 邮件 / Webhook） |

---

## 外部扩展能力

NemesisX 通过 **Skill 技能库、系统内置工具目录、MCP 服务与自定义沙箱工具**扩展 Agent 能力。所有配置按工作空间隔离，接口受 RBAC 权限矩阵与审计日志约束，并可在工作台「新建渗透任务 → 高级配置」中按任务挂载。

### Skill 技能库（`/skills`）

- **4 套开箱即用的系统预置技能**（`source_type=builtin`，工作空间创建时自动初始化，内置技能不可直接编辑/删除，支持启停与「复制为自定义」）：

| 预置技能 | 实战定位 |
| --- | --- |
| **Web 攻击面测绘与信息收集**（`web-recon-baseline`） | 第一波起手探测 SOP：基线指纹、公开 JS / SourceMap 接口与敏感端点提取（Swagger / Actuator / GraphQL 等）、线索分级分流、深度组合验证与止损收敛 |
| **API 认证与越权专项排查**（`api-authz-audit`） | REST / GraphQL 接口认证与越权审计 SOP：角色基线矩阵、未授权访问、IDOR / BOLA、BFLA、JWT 与认证绕过验证、危害闭环与低价值去噪 |
| **常见高危漏洞严谨验证**（`vuln-verify-workflow`） | SQL 注入、RCE、文件读写 / 上传、SSRF、SSTI、XXE、反序列化等高危漏洞的最小无害化验证 SOP、铁证标准与误报排除 |
| **源码风险线索复核**（`sast-triage-guide`） | SAST 线索实战分诊 SOP：路由与鉴权上下文核对、Source → Sink 污点复核、可达性排除、运行态最小复现与误报收敛 |

- **四阶段实战 SOP**：内置正文统一按「适用定位与边界 → 工具适配 → 阶段一 起手探测 → 阶段二 线索分流 → 阶段三 深度利用与组合拳 → 阶段四 止损收敛 → 真洞标准与低价值去噪 → 报告输出对齐」组织，对齐 `replay_http`、`execute_tool`（argv 数组）、MCP 工具协议与去重 / 安全网关约束；确认漏洞统一输出简体中文五段式报告，并附可复制的 Burp Suite Repeater 原始请求包、`curl` 命令或验证脚本。SOP 正文维护在 `app/domain/services/builtin_skill_docs/*.md`。
- **平滑升级与自定义隔离**：应用启动与技能库访问时自动同步内置 Skill，仅原地升级 `builtin` 行的描述、正文与标签，保留原有 `id` 与启停状态，不会覆盖用户自定义或导入的技能（如 `src-hunt`）。

- **外部导入与自定义**：支持上传 `.md`（解析 YAML Frontmatter 的 `name` / `description` / `tags`）或 `.zip` 技能包（提取根目录或一级目录下的 `SKILL.md` 及参考文件摘要，校验路径穿越、符号链接与解压大小），也可在抽屉内使用离线 Monaco Markdown 编辑器直接新建。
- **任务注入与统计**：任务绑定的技能正文按结构化片段注入 Strategist / Operator 系统提示词，并在检查点元数据中留痕；技能库展示调用次数、最近使用时间，以及技能总数 / 已启用 / 累计调用 / 最近活跃 KPI 概览。

### 系统内置工具目录（`/tools` → 系统内置工具）

- 从编排器工具注册表动态汇总全部内置工具：`replay_http`（HTTP 流量重放）、`execute_playbook`（0-Token 复测脚本执行）、`execute_tool`（沙箱安全工具执行）、`search_assets`（资产库检索）、`memory_search`（经验记忆检索），展示中文说明、分类、绑定角色、安全模式与检查点 `TOOL_CALL` 调用次数。
- 支持关键词实时搜索与安全模式筛选，三列卡片网格点击后通过详情抽屉结构化查看参数 Schema。
- 工作空间所有者可对非核心内置工具配置启停开关与调用提示词（核心工具始终启用），支持一键恢复默认；覆盖配置存入 `builtin_tool_overrides` 并在编排器加载工具时生效。

### MCP 服务（`/tools` → MCP 服务）

- 支持 **Streamable HTTP** 与 **SSE** 两种传输接入外部 MCP Server，通过「同步 / 测活」执行 `tools/list` 并缓存工具名称、描述与入参 Schema。
- 任务启动时已启用的 MCP 工具以 `mcp.<server>.<tool>` 动态注册进 Agent 工具集，经控制面 MCP Client 转发 `tools/call`，结果与耗时写入检查点并推送工作台对话流。
- Bearer Token / API Key 经 AES-256-GCM 加密存入凭证管理；Endpoint 遵循 SSRF 防护策略，受控内网 MCP 地址可通过 `MCP_ALLOWED_HOSTS`（主机名 / IP / CIDR 白名单）放行。

### 自定义沙箱工具（`/tools` → 自定义工具）

- 通过 JSON Schema 定义参数、通过 argv 命令模板（如 `nuclei -u {{target}} -severity {{severity}}`）封装安全工具或自定义脚本；禁止 Shell 元字符与 `sh`/`bash` 解释器，参数按 argv 安全渲染。
- 工具经 `nemesis-node` 隔离沙箱执行，所有出站流量强制经过 SafetyGateway 代理与范围校验；标记 `requires_active_mode=true` 的工具在 `READ_ONLY` 任务中自动屏蔽，仅「允许漏洞验证」模式可用。

---

## 架构总览

```mermaid
flowchart TB
  subgraph Web["Web 安全 IDE 工作台 · React 19 / Vite 6 / Tailwind v4"]
    UI["总览 / 渗透任务 / 资产库 / 漏洞中心 / 复测脚本库 / 扫描节点 / 系统设置"]
    WB["工作台：执行大纲 · 对话流 · 拓扑画布 · 任务指挥 · 节点详情"]
    UI --> WB
  end

  subgraph CP["控制面 · FastAPI · Python 3.12"]
    API["REST API · SSE · OpenAPI 3.1"]
    GOV["RBAC · 凭证库 · 不可篡改审计"]
    ENGINE["Agent 编排引擎 · 模型路由池 · 记忆 RAG · SAST"]
    EVENTS["事件总线 · 通知桥 · 任务包归档"]
    API --> GOV
    API --> ENGINE
    API --> EVENTS
  end

  subgraph Node["执行节点 · nemesis-node · Go 单二进制"]
    GRPC["出站 gRPC · TLS 注册 / mTLS 会话"]
    GW["SafetyGateway 安全护栏"]
    SANDBOX["隔离沙箱"]
    RETEST["0-Token 复测引擎"]
    GRPC --> GW
    GW --> SANDBOX
    GW --> RETEST
  end

  UI -->|"REST + SSE"| API
  ENGINE -->|"ControlCommand"| GRPC
  GW -->|"受控代理流量"| TARGET["授权目标资产"]
  CP --- PG[("PostgreSQL 16 + pgvector")]
  CP --- NATS[("NATS JetStream")]
  CP --- S3[("MinIO / S3")]
```

### 一次任务如何跑起来

1. **目标与约束登记**：主分支首次启动时 Planner 读取任务描述与范围备注，拆解为结构化目标（`engagement_goals`）与操作约束（`engagement_constraints`），派生任务级范围规则（`scope_rules`，ALLOW / DENY）并热同步至在线节点网关。
2. **波次规划与派发**：Planner 按波次输出行动方向并派发 Worker 分支（`max_branches` 默认为 `0` 不设上限）；跨波次复用方向去重表，重复方向不会重复派发。
3. **执行、护栏与动态范围**：Worker 分支由 Operator 落地为具体工具调用，经 `RunnerSessionHub` 通过双向 gRPC 流下发至在线扫描节点；节点侧 `SafetyGateway` 校验作用域、操作模式、限速与熔断策略后执行；开启 `auto_expand_scope` 时，工具 / HTTP 响应中发现的新主机经 DENY 范围规则与约束过滤后自动入范围、入库资产并热同步网关；请求 / 响应原始报文压缩为证据胶囊。
4. **验证与证据**：Verifier 判定观测是否构成漏洞并落库；Compactor 在上下文达到窗口阈值时压缩工作记忆；检查点持续发布，驱动工作台实时更新。
5. **波次复盘与收敛**：每波 Worker 跑完后 Planner 汇总本波阶段结论、新增线索 / 资产 / 凭证、确认或疑似漏洞与历史方向，结合待处理规划修订（`PLAN_REVISION`）决定派发下一波或收敛（方向重复、空派发、连续 2 波无产出等均会给出收敛依据）；已完成 / 暂停任务新增目标或变更核心约束时自动唤醒 Planner 复盘。

### 多智能体角色

| 角色 | 默认模型档位 | 职责 | 输入 → 输出 |
| --- | --- | --- | --- |
| **Strategist / Planner**（规划者） | `TIER_1_REASONING` | 首轮通过 `planning_intake` 拆解结构化目标与约束；随后按轮输出行动意图，并在波次复盘中决定派发下一波方向或收敛结束 | 任务描述、结构化目标与约束、活动目标、工作记忆摘要、近期动作哈希、已发现端点、本波汇总与规划修订、历史经验、可用工具 → 结构化决策 JSON（`assign` / `dispatch` / `finalize`） |
| **Operator**（执行者） | `TIER_2_WORKHORSE` | 将 Planner 给出的任务落地为一次具体工具调用，在 READ_ONLY / 主动验证模式与任务约束内选择工具与参数 | 任务、目标、工作记忆摘要、结构化约束与规则、鉴权上下文键名、可用工具 → 工具名与参数 JSON |
| **Verifier**（验证者） | `TIER_1_REASONING` | 对工具执行观测进行判定，确认漏洞及严重级别 | 工具、目标 URL、状态码、拦截标记、证据 SHA-256、响应片段 → 判定结果 JSON，确认后写入漏洞并发布 `finding.confirmed` |
| **Compactor**（压缩者） | `TIER_3_FAST` | 上下文占用达到窗口 70% 时压缩工作记忆 | 当前快照、上下文 token、窗口大小、占用比 → 精简后的工作记忆摘要 |
| **SideQuestion**（AI 助手） | 按配置路由 | 回答操作者在工作台发起的旁路提问，只读上下文，不写检查点、不污染主分支 | 问题与当前任务上下文 → 回答文本 |

### 编排主循环与分支回溯

- **状态快照**：每步将 `CheckpointStateSnapshot v1.0` 持久化到 `checkpoint_nodes`，节点类型包括 `PLAN`、`TOOL_CALL`、`FINDING_DISCOVERY`、`COMPACTION`、`HUMAN_INTERVENTION`、`PLAN_REVISION`、`SAST_HYPOTHESIS`，构成工作台「探索路径」的数据源。
- **工具下发**：内置工具包括 `replay_http`、`execute_playbook`、`execute_tool`、`search_assets`、`memory_search`，并支持 MCP 工具动态注册为 `mcp.<server>.<tool>`。
- **多轮波次规划（Planner → Workers → Planner）**：主分支担任 Planner 派发探索分支作为 Worker，每波分支跑完后自动进入 Planner 复盘，注入本波汇总、新线索 / 资产 / 凭证、历史方向与待处理修订；支持跨波次方向去重、空派发拦截与连续 2 波无产出止损，并在计划节点与事件中给出收敛依据；`max_branches=0` 默认不限制分支数量。
- **结构化目标、约束与范围规则**：`engagement_goals` 记录目标漏洞类、状态与证据摘要；`engagement_constraints` 以 ALLOW / DENY 管理范围、漏洞规则、配额、认证等操作约束并注入规划与执行提示词；任务级 `scope_rules` 支持 ALLOW / DENY 与 `MANUAL` / `DERIVED` / `AUTO` 来源，增删改实时热同步至在线 Runner 的 SafetyGateway。
- **动态测绘范围与自动唤醒**：开启 `safety_policy.auto_expand_scope` 后，工具 / HTTP 响应中发现的新主机经 DENY 范围规则与约束过滤后自动写入范围规则与资产库并热同步网关；目标 / 约束变更写入 `PLAN_REVISION` 检查点，运行中任务在下一轮复盘优先读取，`COMPLETED` / `PAUSED` 任务则自动切回 `RUNNING` 进入 Planner 复盘并派发新波次。
- **三重刹车**：归一化动作哈希连续 3 次无增量判定 `STALLED`；达到 `max_steps` / `max_tokens` 预算优雅收尾；全局取消广播 `cancel_task` 并落 `CANCELLED`。
- **Fork 与干预**：任意检查点均可 Fork 出新分支，`POST /api/v1/engagements/{eid}/checkpoints/{cid}/fork` 与 `POST /api/v1/engagements/{eid}/interventions` 支持注入 `instruction_override` 与 `injected_headers`；分支写入资产与漏洞时使用 `INSERT ... ON CONFLICT DO UPDATE` 原子去重。
- **任务启动后的配置锁**：任务一旦离开 `DRAFT` 状态，执行参数（目标描述、节点选择、步数/Token 预算等）全部锁定，仅允许修改任务名称与切换安全工作模式；修改其他配置返回 `409 Conflict`。

### 模型路由、记忆与 SAST

- **模型路由池**：`ModelRouter` 统一封装四类供应商适配器，按角色档位与权重选路；429 / 5xx 做最多 2 次指数退避重试；连续 3 次失败标记 `DEGRADED` 并冷却 60 秒后切换备用端点；API Key 从凭证库解密注入；每次调用写入 `llm_invocation_logs`。统一解析 OpenAI / DeepSeek / Anthropic / Gemini 的 Prompt Cache 命中 Token，并在任务列表、工作台顶栏、执行大纲与对话流按「入 · 缓 · 出」三段式展示。工作空间可在「系统设置 → 模型路由」配置端点并探活。
- **经验记忆**：`MemoryDistiller` 对来源 URL、域名、IP、邮箱、凭证与长令牌脱敏后写入 `experience_memories`；`MemoryService` 使用 pgvector 余弦距离结合技术栈标签检索 Top-5（阈值 ≥ 0.78，仅限当前工作空间或全局经验）。
- **源码分析**：`app/sast/` 基于 Tree-sitter 提取路由、鉴权拓扑与 SQL 注入 / 命令执行 / SSRF / 反序列化 Sink，标记 `source=SAST_EXTRACTED` 资产并注入 `SAST_HYPOTHESIS` 检查点；忽略 `.git`、`node_modules`、`vendor`，单文件 ≤ 1 MB，整库超时 120 秒。
- **0-Token 复测闭环**：漏洞确认后自动编译 NemesisX YAML 复测脚本并确定性回放；`auto` 模式下若无可用脚本或结果为 `INCONCLUSIVE` / `ERROR`，则回放证据请求交由 Verifier 做 AI 自适应验证，两种路径均记录 `RetestRun` 并驱动漏洞状态流转。

---

## 快速开始

### 一键全栈启动（Docker Compose）

前置：Docker 与 Docker Compose v2。

```bash
cp deploy/.env.example deploy/.env
# 首次启动前建议按需修改 deploy/.env 中的密钥与端口；本地默认值可直接运行
docker compose -f deploy/docker-compose.yml --env-file deploy/.env --profile full up -d --build
docker compose -f deploy/docker-compose.yml --env-file deploy/.env --profile full ps
```

启动后包含 PostgreSQL 16 + pgvector、NATS JetStream、MinIO、控制面（内嵌 gRPC 与事件总线）、默认扫描节点（自动注册）与 Web 工作台（Nginx 托管 SPA，并代理 `/api` 与 SSE）。

| 服务 | 默认地址 |
| --- | --- |
| Web 工作台 | `http://localhost:8080` |
| 控制面 API / Swagger 文档 | `http://localhost:8000`（`/docs`） |
| 节点接入（TLS） | `localhost:7443` |
| 节点会话与上传（mTLS） | `localhost:7444` |
| PostgreSQL | `localhost:5432` |
| NATS JetStream / 监控 | `nats://localhost:4222` / `http://localhost:8222` |
| MinIO API / 控制台 | `http://localhost:9000` / `http://localhost:9001` |

**首次初始化**

1. 打开 `http://localhost:8080/login` 切换到注册，首个注册账号自动成为系统管理员；
2. 在「系统设置 → 工作区」创建工作空间；
3. 在「系统设置 → 凭证管理」录入模型 API Key；
4. 在「系统设置 → 模型路由」添加端点并点击测试连通性。

> 容器默认不包含任何模型密钥。停止服务：`docker compose ... down`（保留数据）；`down -v` 清除数据卷。

### 本地开发

前置：Docker、Python ≥ 3.12、Go ≥ 1.23、Node ≥ 22、`buf`（`npm i -g @bufbuild/buf`）。

```bash
# 1) 启动基础设施（PostgreSQL / NATS / MinIO）
cp deploy/.env.example deploy/.env
docker compose -f deploy/docker-compose.yml --env-file deploy/.env up -d

# 2) 控制面
cd services/control-plane
python -m venv .venv
.venv/Scripts/python.exe -m pip install -e ".[dev]"      # Linux/macOS 使用 .venv/bin/python
.venv/Scripts/python.exe -m alembic upgrade head
.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# 3) 扫描节点（可选，用于真实执行）
cd ../../services/execution-node
go build -o bin/nemesis-node ./cmd/nemesis-node
./bin/nemesis-node --mode all --health-addr 127.0.0.1:8081

# 4) Web 工作台（/api 代理到 127.0.0.1:8000）
cd ../../web && npm install && npm run dev              # http://127.0.0.1:5173
```

> 若无法访问 pypi.org，可追加 `-i https://mirrors.aliyun.com/pypi/simple --trusted-host mirrors.aliyun.com`；本地联调建议开启 `EVENT_BUS=auto` 与 `GRPC_EMBED_ENABLED=true`。

### 内网独立部署扫描节点

隔离内网主机只需能够出站访问控制面的 `7443` / `7444`：

```bash
# 1) 获取控制面 CA 证书
docker cp nemesisx-control-plane:/app/data/pki/control-plane-ca.crt ./control-plane-ca.crt

# 2) 在「扫描节点」页生成一次性接入密钥（或使用 deploy/.env 中的 RUNNER_AUTO_BOOTSTRAP_TOKEN）

# 3) 启动节点（首次注册后证书落盘于 --state-dir，后续重启无需再次使用密钥）
nemesis-node --mode all \
  --control-plane-addr 192.168.10.20:7443 \
  --ca-cert ./control-plane-ca.crt \
  --bootstrap-token "<节点接入密钥>" \
  --runner-name intranet-runner-01 \
  --labels zone=intranet,cap=docker \
  --state-dir /var/lib/nemesis-node \
  --health-addr 0.0.0.0:8081 \
  --gateway-addr 0.0.0.0:8080
```

跨主机接入需在 `deploy/.env` 设置 `GRPC_ADVERTISE_HOST=<控制面可达 IP 或域名>` 与 `GRPC_TLS_EXTRA_SANS=<同一地址>,control-plane,localhost,127.0.0.1`，确保通告的 mTLS 地址位于服务端证书 SAN 中。节点的沙箱执行依赖本机 `docker` / `podman` CLI（可配 gVisor `--sandbox-runtime-class runsc`）。

---

## 安全设计

| 维度 | 设计 |
| --- | --- |
| **认证与会话** | Argon2id 口令哈希；HS256 JWT 默认 24 小时（`ACCESS_TOKEN_EXPIRE_MINUTES=1440`）；登录失败统一文案并等时校验；前端对已认证请求的 401 自动清理会话并返回原页面 |
| **凭证保护** | AES-256-GCM 加密（`enc:v1:` 前缀，随机 96-bit nonce）；明文仅在显式揭示接口返回并写入审计；节点接入密钥仅存 SHA-256；LLM API Key 加密入库或仅用于临时探活 |
| **租户隔离与权限** | 仓储层强制附加 `workspace_id` 与软删除条件，非成员统一返回 404；RBAC 矩阵镜像到前端 `<RequirePermission />`；`SYSTEM_ADMIN` 全局放行但操作留痕 |
| **审计不可篡改** | 关键操作同事务写入 `audit_logs`，数据库触发器 `trg_audit_logs_immutable` 拒绝 UPDATE / DELETE，快照自动脱敏；任务删除支持按项选择性清理关联数据（共享资产只解绑不误删） |
| **节点安全** | 扫描节点只发起出站连接，首次注册经 CSR 签发客户端证书，会话与证据上传走双向 TLS；网关四重拦截且响应头 `X-Nemesis-Block-Reason` 可追溯 |
| **通知与归档** | Webhook / 通知渠道保存与投递时均做 SSRF 校验（解析全部 IP、固定解析地址、正确 Host / SNI）；通知正文脱敏；`.nmx` 任务包脱敏导出并在导入时校验路径、大小与逐文件 SHA-256 |
| **生产保护** | `APP_ENV=production` 时若仍使用开发默认 JWT 或 Vault 密钥，应用拒绝启动 |

---

## 仓库结构

```text
NemesisX/
├── proto/                                # 跨语言契约（Protobuf / Buf）
│   └── runner/v1/runner.proto            # EnrollRunner / EstablishSession / UploadEvidence
├── services/
│   ├── control-plane/                    # Python 3.12+ / FastAPI 控制面
│   │   ├── app/
│   │   │   ├── api/                      # REST 路由、SSE、任务干预与删除清理
│   │   │   ├── core/                     # 配置 / 密码与 JWT / AES-256-GCM / RBAC / 错误模型 / PKI
│   │   │   ├── domain/                   # SQLAlchemy 模型 / Schemas / 业务服务 / 资产 DSL / 内置 Skill SOP 文档
│   │   │   ├── engine/                   # 多智能体编排 / LLM 路由 / 记忆 / 工具 / 复测 / 模型探活
│   │   │   ├── events/  notify/  archive/  playbook/  sast/
│   │   │   └── infra/                    # 数据库仓储、gRPC 服务、Runner Hub、证据存储
│   │   ├── migrations/                   # Alembic 迁移（UUIDv7、pgvector HNSW、审计不可变触发器）
│   │   ├── scripts/  tests/  Dockerfile
│   └── execution-node/                   # Go 1.23+ 单二进制 nemesis-node
│       ├── cmd/nemesis-node/
│       └── internal/                     # runner / gateway / sandbox / replay / config / health
├── web/                                  # React 19 + Vite 6 + Tailwind v4 安全 IDE 工作台
│   ├── src/
│   │   ├── api/                          # fetch 封装 + OpenAPI 生成类型
│   │   ├── components/                   # 应用壳、抽屉、基础 UI 组件、离线 Monaco 封装
│   │   ├── features/                     # auth / dashboard / engagements / assets / findings /
│   │   │                                 # playbooks / runners / settings / workbench
│   │   └── lib/  routes/  stores/  styles/  test/
│   ├── Dockerfile / nginx.conf
│   └── vitest.config.ts
├── deploy/
│   ├── docker-compose.yml                # 基础基础设施 + --profile full 全栈应用
│   └── .env.example
├── scripts/
│   ├── selfcheck.sh                      # 全量自检
│   └── fullstack_smoke.py                # 全栈容器冒烟验收
├── docs/                                 # 架构、数据模型、Agent、网关与前端设计文档
└── CLAUDE.md / PROJECT_STATE.md
```

---

## 主要 API 与契约

- 统一响应信封 `{"data": ..., "meta": {"request_id": ..., "pagination": ...}}`；错误遵循 RFC 9457 `application/problem+json`；`X-Request-ID` 贯穿请求与日志。
- 接口分组：`/auth`、`/workspaces`（成员、凭证、资产、漏洞、复测、脚本、扫描节点、模型路由、通知渠道、审计、总览、任务包恢复）、`/engagements`（创建 / 控制 / 检查点 / Fork / 干预 / 事件流 / 重放 / 归档 / 侧边提问 / 选择性删除 / 目标与约束 / 范围规则 / 探索分支）、`/findings`、`/playbooks`、`/runners`、`/llm-endpoints`、`/notification-channels`。
- 实时事件：`GET /api/v1/engagements/{eid}/events`（SSE，支持 `Last-Event-ID` 头或 `last_event_id` 查询参数续传，`max_events` 控制回放上界）。事件类型包括 `checkpoint.created`、`traffic.telemetry`、`tool.output.chunk`、`finding.discovered`、`finding.confirmed`、`gateway.alert`、`engagement.status`。

契约生成：

```bash
cd proto && buf lint && buf generate          # Protobuf → Go / Python（产物禁止手改）

# OpenAPI 3.1 → 前端类型化客户端
cd services/control-plane && .venv/Scripts/python.exe scripts/export_openapi.py
cd web && npm run gen:api
```

---

## 配置项

主要环境变量（完整示例见 `deploy/.env.example`）：

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `APP_ENV` | `development` | 设为 `production` 时强制校验密钥 |
| `DATABASE_URL` | 本地 compose 连接串 | PostgreSQL 异步连接串 |
| `JWT_SECRET_KEY` / `VAULT_MASTER_KEY` | 开发默认值 | 生产必须替换 |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `1440` | JWT 有效期（分钟） |
| `EVENT_BUS` | `auto` | `auto` / `nats` / `memory` |
| `NATS_URL` | `nats://localhost:4222` | NATS JetStream 地址 |
| `EVIDENCE_BACKEND` / `S3_*` | `s3` / MinIO | 证据对象存储，开发可降级 `local` |
| `GRPC_EMBED_ENABLED` | `false`（容器为 `true`） | 控制面进程内嵌 gRPC |
| `GRPC_HOST` / `GRPC_PORT` / `GRPC_MTLS_PORT` | `127.0.0.1`（容器为 `0.0.0.0`）/ `7443` / `7444` | gRPC 监听 |
| `GRPC_ADVERTISE_HOST` / `GRPC_TLS_EXTRA_SANS` | 空 | 跨主机部署时证书 SAN 与通告地址 |
| `RUNNER_AUTO_BOOTSTRAP_TOKEN` | 空 | 预置可复用节点接入密钥（容器编排使用） |
| `NOTIFICATION_AUTO_DISPATCH` | `true` | 事件命中规则时自动投递通知 |

---

## 测试与自检

```bash
bash scripts/selfcheck.sh                 # 全量自检
python scripts/fullstack_smoke.py         # 全栈容器冒烟（需全栈容器已启动）
```

自检覆盖：`buf lint` → Go 格式化 / 静态检查 / 单测 / 构建与健康检查 → 启动基础设施 → Alembic 迁移与一致性检查 → 控制面静态检查与测试（含真实 PostgreSQL、MinIO、NATS、gRPC 端到端）→ 导出 OpenAPI 并生成前端类型 → 前端类型检查 / Vitest / 生产构建（校验 Monaco 本地 worker、产物零外部 CDN 引用）→ Compose 配置校验（基础与全栈）→ 单文件行数（≤600）与 `any` / `@ts-ignore` 红线扫描。

单独运行：

```bash
# 后端（需要 compose 基础设施已启动）
cd services/control-plane && .venv/Scripts/python.exe -m pytest -q

# 扫描节点
cd services/execution-node && go test ./...

# 前端
cd web && npm run typecheck && npm run test
```

---

## 里程碑

| 里程碑 | 内容 | 提交 |
| --- | --- | --- |
| M0 | Monorepo 脚手架、Protobuf 契约、基础设施编排 | `2b403ca` |
| M1 | 数据模型与迁移、RBAC、凭证库、资产 DSL、审计 | `9bc65f2` |
| M2 | 扫描节点、gRPC 会话、安全护栏网关、沙箱、0-Token 复测引擎 | `ed061b5` |
| M3 | 多智能体编排、LLM 路由池、经验记忆 RAG、SAST、复测脚本编译器、工具目录与 MCP | `7712ae9` |
| M4 | 实时事件流、全量业务闭环、安全 IDE 工作台、类型化客户端 | `0b96323` |
| M5 / M6 | 通知自动广播、任务包恢复回写对象存储、Monaco 离线打包、全栈容器化与交互体验升级 | `b766442` |
| M7 | 全模块 CRUD、渗透任务列表与全站表格规范、编辑配置锁定、工作台执行大纲 / 对话流 / 任务指挥输入框 | `25c2aeb` |
| M8 | 任务选择性清理参数与专属删除确认弹窗（磨砂遮罩、深浅主题适配） | `0bdc578` |
| M9 | 全站极简视觉统一、漏洞五段式报告标准、Token「入 · 缓 · 出」与 Prompt Cache 统计 | `78d4d6d` |
| M10 | 多轮波次规划（Planner → Workers → Planner）、无限分支与止损收敛 | `ef78a62` |
| M11 | 结构化目标与约束、任务级范围规则（含 DENY）与网关热同步 | `b6c4da7` |
| M12 | 动态测绘入范围（`auto_expand_scope`）与规则变更自动唤醒规划 | `fa38276` |
| M13 | 4 个内置 Skill 实战化四阶段 SOP 重写与启动平滑同步 | `a16a1f2` |

---

## 文档

- [`docs/01-architecture-and-tech-stack.md`](./docs/01-architecture-and-tech-stack.md)：总体架构与技术栈
- [`docs/02-data-model-rbac-and-workflows.md`](./docs/02-data-model-rbac-and-workflows.md)：数据模型、RBAC 与业务流程
- [`docs/03-agent-dag-llm-router-and-sast.md`](./docs/03-agent-dag-llm-router-and-sast.md)：Agent DAG、LLM 路由与 SAST
- [`docs/04-execution-node-gateway-and-playbook.md`](./docs/04-execution-node-gateway-and-playbook.md)：执行节点、安全护栏与复测脚本
- [`docs/05-frontend-ide-workbench-and-contracts.md`](./docs/05-frontend-ide-workbench-and-contracts.md)：前端工作台与契约
- [`CLAUDE.md`](./CLAUDE.md)：工程规范与红线
- [`PROJECT_STATE.md`](./PROJECT_STATE.md)：当前阶段与后续计划

<div align="center">
  <sub>NemesisX · 仅用于已获得明确授权的安全评估</sub>
</div>
