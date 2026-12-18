# NemesisX 全局架构与技术栈选型规范 (v1.1)

## 1. 项目定位与核心设计哲学

**NemesisX** 是一款面向企业级安全团队的新一代**人机协同自动化渗透测试与漏洞生命周期管理平台**。它旨在解决传统安全扫描器“缺乏逻辑推理”与早期 AI 安全工具“单体耦合、高危不可控、复测成本高、难以团队协作”的痛点。

### 核心设计原则
1. **控制面与执行面彻底解耦**：核心大脑（编排、记忆、数据）与触手（流量代理、沙箱工具、内网探测）分离，支持单机一体化部署与企业级跨网段分布式扩展。
2. **网络层物理护栏优先于 Prompt 约束**：绝不单纯依赖大模型的“自觉性”控制攻击边界，所有范围校验、只读拦截、速率限制与熔断均下沉至确定性网络网关层执行。
3. **从“概率性探索”向“确定性资产”沉淀**：AI 负责高难度的逻辑漏洞探索与利用链推演，一旦验证成功，自动编译为 0 Token 消耗的确定性验证剧本（Playbook），服务于高频回归与 CI/CD。
4. **人机协同（Human-in-the-Loop）一等公民**：摒弃黑盒挂机模式，提供类似代码 IDE 的交互体验，支持攻击路径可视化、随时暂停介入、会话分支（时间旅行）与流量重放。

---

## 2. 领域统一语言（Ubiquitous Language）

所有模块的代码命名、API 路径、数据库建模与前端文案必须严格遵守以下术语映射：

| 领域术语 | 英文标识 | 业务定义 |
| :--- | :--- | :--- |
| **工作空间** | `Workspace` | 多租户隔离的顶层边界，对应一个组织或独立业务线，包含独立的资产库、凭证与 RBAC 策略。 |
| **评估战役** | `Engagement` | 一次完整的安全评估任务（支持黑盒、灰盒、白盒关联），包含目标范围、安全护栏策略与时间窗口。 |
| **执行节点** | `Runner` | 部署在云端或目标内网的轻量级无状态执行代理，负责拉起沙箱容器与运行探测工具。 |
| **安全网关** | `SafetyGateway` | 强制接管所有执行节点出站流量的 MITM 代理层，负责流量捕获、范围鉴权、只读拦截与熔断限速。 |
| **思维分支** | `Branch` | 智能体执行过程中的有向无环图（DAG）轨迹节点，支持从任意历史检查点（Checkpoint）分叉重演。 |
| **确定性剧本** | `Playbook` | 由已确认漏洞自动编译生成的标准化验证脚本（YAML/Python/Playwright），用于 0 Token 确定性复测。 |
| **证据胶囊** | `EvidenceCapsule` | 与漏洞绑定的不可变原始流量包、请求响应快照、截图及源码行号索引的归档单元。 |

---

## 3. 全局系统架构

系统采用 **Control Plane（控制面）+ Execution Plane（执行面）+ Workbench（安全 IDE 工作台）** 的三层事件驱动架构。

> **内网穿透通信约束**：远程隔离内网中的 `Execution Plane` 仅需向控制面发起**单条出站 mTLS gRPC 连接**，所有指令下发、流量遥测与证据归档均复用该加密隧道回传至控制面，再由控制面写入 NATS JetStream 与 S3/MinIO（单机或同内网集群部署时，可选开启直连卸载模式）。

```mermaid
graph TB
    subgraph Client ["Workbench 前端 (安全 IDE 工作台)"]
        UI[React 19 + Vite SPA]
        Canvas[攻击路径拓扑画布 / XYFlow]
        Editor[HTTP/PoC 编辑器 / Monaco]
    end

    subgraph ControlPlane ["Control Plane 控制面 (Python / FastAPI)"]
        API[REST API & RBAC 鉴权网关]
        SSE[实时事件流推送 / SSE]
        Orchestrator[多智能体编排引擎 & DAG 状态机]
        ModelRouter[LLM 路由池 / 健康检查 / 重试]
        SAST[静态代码分析引擎 / Tree-sitter]
        PlaybookComp[PoC-to-Playbook 剧本编译器]
        Ingest[gRPC 节点网关 & 遥测/证据中继]
        NotifySvc[多渠道告警与脱敏服务]
    end

    subgraph Backbone ["数据与事件底座"]
        PG[(PostgreSQL 16 + pgvector<br/>关系数据 + 经验向量库)]
        NATS[(NATS JetStream<br/>分布式事件总线 & 任务队列)]
        S3[(S3 / MinIO<br/>不可变流量证据 & 源码归档)]
    end

    subgraph ExecutionPlane ["Execution Plane 分布式执行面 (Go)"]
        Runner[Distributed Runner 节点<br/>纯出站 gRPC mTLS 反向注册]
        Gateway[Deterministic Safety Gateway<br/>MITM 代理 / 范围护栏 / 熔断器]
        Sandbox[隔离沙箱池<br/>Docker / Podman / gVisor]
        MCP[外部 MCP 工具桥接]
    end

    UI <-->|REST / SSE| API
    API <--> PG
    Orchestrator <--> PG
    Orchestrator <--> NATS
    Orchestrator <--> ModelRouter
    Orchestrator <--> SAST
    Orchestrator <--> PlaybookComp
    Ingest -->|发布遥测事件| NATS
    Ingest -->|流式归档证据| S3
    NATS <--> SSE
    NATS <--> NotifySvc

    Ingest <==>|单通道 mTLS gRPC 双向流| Runner
    Runner --> Sandbox
    Runner --> MCP
    Sandbox -->|强制代理环境变量| Gateway
    Gateway -->|合规出站流量| Target((目标业务系统))
    Gateway -->|遥测与证据流回传| Runner
```

---

## 4. 技术栈选型规范

采用 **Python（AI 大脑与代码分析）+ Go（网络网关与分布式执行节点）+ React Vite（重交互 IDE 前端）** 的异构协同架构，精准匹配各层面的工程优势。

| 层级 | 核心技术选型 | 选型理由与定位 |
| :--- | :--- | :--- |
| **控制面与 AI 编排** | **Python 3.12+**, **FastAPI**, **Pydantic v2**, **SQLAlchemy 2.0 (Async)**, **Alembic** | 拥有最成熟的 LLM 生态、原生异步支持；便于实现复杂的多智能体 DAG 状态机、上下文压缩、Tree-sitter 静态代码审计及动态剧本编译。 |
| **网关与分布式执行面** | **Go 1.23+**, **ConnectRPC / gRPC**, **net/http + crypto/tls** | 单文件静态编译，零依赖部署至客户内网；Goroutine 天然适合高并发 HTTPS MITM 流量拦截、精确的令牌桶限速与熔断控制。 |
| **沙箱运行时** | **Docker / Podman SDK** (抽象 `SandboxProvider` 接口，可选 gVisor) | 每次工具调用或脚本执行均在受限网络/文件系统的临时容器中运行，彻底隔离宿主机风险。 |
| **核心数据库** | **PostgreSQL 16+** + **`pgvector`** 扩展 | 单一数据库同时满足强事务关系模型（多租户/RBAC/漏洞工作流）、JSONB 灵活资产属性及跨任务经验向量检索（Experiential RAG），极简运维。 |
| **消息与事件总线** | **NATS JetStream** | 极轻量单二进制部署，同时承担分布式任务队列、Runner 心跳、实时流量遥测流以及向前端 SSE 广播的 Pub/Sub 职责。 |
| **对象存储** | **S3 兼容接口**（生产用 MinIO/AWS S3，单机开发自动降级本地文件系统） | 持久化存储海量原始 HTTP 流量证据胶囊、浏览器截图、任务归档包与待审计源码包。 |
| **前端工作台** | **React 19**, **Vite 6**, **TypeScript 5.x**, **TanStack Router & Query**, **Zustand** | 摒弃 SSR 框架，专注构建高性能客户端 IDE 体验，零水合负担，打包为纯静态资源便于任意部署。 |
| **前端 UI 与可视化** | **Tailwind CSS v4**, **Radix UI / Shadcn**, **XYFlow (React Flow)**, **Monaco Editor**, **Allotment** | `XYFlow` 驱动实时攻击路径拓扑画布；`Monaco` 提供专业级 HTTP 报文与剧本编辑体验；`Allotment` 实现 IDE 级自由分屏布局。 |
| **跨服务契约** | **Protobuf (Buf)** + **OpenAPI 3.1** | 强制契约优先（Contract-First），通过工具自动生成 Go/Python 的 gRPC 代码与 TypeScript 前端 SDK。 |

---

## 5. 六大核心超越特性架构规范

### ADR-01：分布式沙箱执行面（Control Plane + Runner）
* **通信模式**：Runner 主动向控制面发起基于 **mTLS（双向证书认证）** 的 gRPC 双向长连接，天然支持 NAT 穿透，无需在客户内网开放入站端口；流量遥测与原始证据默认复用该 gRPC 隧道回传控制面，由控制面统一中继至 NATS 与 S3（单机或同 VPC 部署时可选开启直连卸载）。
* **标签路由调度**：Runner 启动时上报自身标签（如 `zone:intranet-prod`, `region:hk`, `cap:playwright`）。创建评估战役时可指定目标 Runner 池，实现多出口 IP 轮换与内网定向渗透。
* **沙箱生命周期**：所有外部安全工具、Python 脚本、无头浏览器均在 Runner 调度的临时沙箱容器内运行；容器禁止直接访问外网，强制通过宿主机回环接口注入 `SafetyGateway` 代理。

### ADR-02：物理级网络防线（Deterministic Safety Gateway）
在 Go 编写的 MITM 流量网关层实现四重硬性拦截机制：
1. **严格范围围栏（Scope Enforcer）**：基于 CIDR、域名通配符、端口与 URL 路径正则校验，任何越界请求直接返回 `403 Blocked by NemesisX Scope Guard`，绝不发出真实网络包。
2. **分级授权模式（Operation Mode）**：
   * `READ_ONLY`（侦察模式）：网络层强制阻断 `POST/PUT/DELETE/PATCH` 以及匹配高危关键词的请求（可配置白名单用于登录鉴权）。
   * `ACTIVE_VERIFY`（授权验证模式）：允许受控的 Payload 投递，但仍受黑名单（如禁止 `DROP TABLE`、禁止高频 DoS 特征）保护。
3. **自适应熔断器（Circuit Breaker）**：按目标 Host 维度实时统计 QPS 与状态码。若 10 秒内 `502/503/504` 或连接超时比例超过阈值，网关自动触发指数退避降速或挂起任务，并向编排引擎发送 `TARGET_DEGRADED` 事件。
4. **WAF 感知与策略切换**：识别主流 WAF 拦截特征（特定状态码/响应头/质询页面），自动通知编排器切换低频探测或更换 Runner 出口。

### ADR-03：零 Token 复测引擎（PoC-to-Playbook）
* **自动化编译**：当漏洞状态流转为 `CONFIRMED` 时，触发 `PlaybookCompiler` 服务。该服务提取与该漏洞关联的 `EvidenceCapsule`（含前置认证步骤、关键请求序列、响应断言特征），生成标准化的确定性验证剧本（支持 **NemesisX YAML DSL** 或 **受限 Python 断言脚本**）。
* **纯代码回归执行**：发起漏洞复测（Retest）或接入 CI/CD 流水线时，控制面直接将 `Playbook` 下发至 Runner 的轻量执行器，**0 LLM Token 消耗、秒级完成验证**。仅当确定性剧本因接口结构大幅变动而报错时，才按需降级唤醒 AI 智能体进行自适应重测。

### ADR-04：跨任务经验库（Experiential RAG）与会话时间旅行
* **跨任务经验沉淀**：每次任务结束或专家人工介入纠正 AI 思路后，系统将“技术栈指纹 + 遇到的障碍 + 最终成功的绕过/利用思路”脱敏提炼为结构化经验条目，向量化存入 PostgreSQL `pgvector`。新任务启动侦察后，自动检索高相似度历史经验注入规划上下文。
* **DAG 检查点与会话分叉（Session Branching）**：
  * 智能体的每一次状态变更（工具调用、上下文压缩、发现新资产）均作为不可变节点（`Checkpoint`）写入数据库，形成树状 DAG 结构，而非线性聊天记录。
  * 安全专家可在任意历史节点点击 **“Fork 分支”**，修改系统指令、注入手工获取的 Auth Token 或指定新目标，系统立即从该快照恢复状态并沿新分支并行探索。

### ADR-05：灰盒/白盒融合引擎（SAST + DAST 联动）
* **代码接入**：创建 `Engagement` 时支持关联 Git 仓库（支持 SSH/PAT）或上传源码归档包。
* **轻量级静态提取**：控制面内置基于 **Tree-sitter** 的多语言 AST 解析器，在任务初始化阶段自动提取：
  * 完整后端路由表与隐藏 API 端点（解决黑盒爬虫漏扫问题）。
  * 鉴权中间件映射关系（自动标记缺失鉴权校验的敏感接口）。
  * 参数反序列化、SQL 拼接、SSRF/文件操作等高危 Sink 点与源码行号。
* **动态联动闭环**：静态分析产出的“疑似漏洞假设队列”直接喂给动态渗透智能体，由其针对性构造 HTTP Payload 通过 `SafetyGateway` 进行实网验证，实现“源码定位 + 动态实锤 + 流量证据”的三位一体报告。

### ADR-06：企业级多租户 RBAC 与安全 IDE 工作台
* **RBAC 权限模型**：内置 `SystemAdmin`、`WorkspaceOwner`、`RedTeamOperator`（可发起/干预任务）、`SecurityAuditor`（只读查看报告与证据）四级角色；所有敏感操作（修改范围、导出流量、变更模式）强制写入不可篡改的审计日志。
* **安全 IDE 交互范式（取代传统多 Tab 后台）**：
  * **全局左侧极简导航**：仪表盘、战役列表、全局资产库（支持类 SQL/DSL 检索）、漏洞中心、剧本库、执行节点管理、系统设置（LLM 池/通知渠道/审计）。
  * **战役详情页（核心工作台）**：采用三栏可拖拽分屏（Allotment）：
    * **主视区（中）**：实时交互式 **攻击路径拓扑画布（XYFlow）**，动态绘制 `资产 -> 端点/源码 -> 探索分支 -> 漏洞` 的推演图谱；支持一键切换至“纯对话/时间线视图”。
    * **检视器（右）**：点击画布任意节点，右侧联动展示该节点的 AI 思维链、关联的原始 HTTP 流量（支持 Monaco 编辑器直接修改并一键重放）、或关联的源码片段。
    * **底部抽屉（下）**：可折叠的实时终端日志、全局实时流量瀑布流（Live Traffic Stream）与人工干预指令输入框。

---

## 6. Monorepo 目录结构规范

项目采用清晰的 Monorepo 布局，严格隔离控制面、执行面、前端与跨语言协议契约：

```text
nemesisx/
├── proto/                      # 跨语言契约源 (Protobuf + OpenAPI 规范)
│   ├── runner/v1/              # Control Plane <-> Runner gRPC 定义
│   └── telemetry/v1/           # 流量遥测与事件流 Schema
├── services/
│   ├── control-plane/          # Python (FastAPI) 核心控制面
│   │   ├── app/
│   │   │   ├── api/            # REST 路由、SSE 推送与 RBAC 依赖注入
│   │   │   ├── core/           # 配置、安全加密、日志与 OpenTelemetry
│   │   │   ├── domain/         # 领域模型、状态机与业务规则 (DDD)
│   │   │   ├── engine/         # 多智能体 DAG 编排、上下文压缩、LLM 路由池
│   │   │   ├── sast/           # Tree-sitter 源码解析与灰盒联动引擎
│   │   │   ├── playbook/       # PoC-to-Playbook 编译器
│   │   │   ├── notify/         # 飞书/钉钉/企微/Slack/Email/Webhook 告警与脱敏
│   │   │   └── infra/          # PostgreSQL/pgvector、NATS、S3、gRPC 节点网关
│   │   └── migrations/         # Alembic 数据库迁移脚本
│   └── execution-node/         # Go 分布式执行面（单二进制双模式：Runner + Gateway）
│       ├── cmd/nemesis-node/   # CLI 入口
│       └── internal/
│           ├── gateway/        # MITM 代理、范围护栏、只读拦截、熔断器
│           ├── runner/         # gRPC 客户端、任务调度、心跳管理
│           ├── sandbox/        # Docker/Podman 容器沙箱生命周期管理
│           ├── replay/         # 0-Token 确定性 Playbook 执行器
│           └── mcp/            # 外部 MCP 工具桥接客户端
├── web/                        # React 19 + Vite 安全 IDE 工作台
│   ├── src/
│   │   ├── api/                # 由 OpenAPI 自动生成的强类型客户端
│   │   ├── features/           # 按业务域垂直切片 (workbench, canvas, assets, findings, playbooks)
│   │   ├── components/         # 基础设计系统组件与分屏/编辑器封装
│   │   └── stores/             # Zustand 状态与 SSE 事件订阅
├── deploy/                     # Docker Compose (开发/单机)、Helm Chart (企业集群)
└── docs/                       # 架构与各阶段开发规范文档
```

---

## 7. 非功能性需求与 Coding AI 编码红线

后续所有 Coding AI 在基于本文档及子文档编写代码时，必须严格遵守以下工程底线：

1. **强类型与契约优先**：先修改 `proto/` 或 OpenAPI Schema 并生成代码，再编写业务逻辑；Python 代码必须 100% 覆盖类型注解并通过 `mypy` 校验，TypeScript 严禁使用 `any`。
2. **安全内生原则**：
   * 通知模块的 Webhook 与资产同步模块必须内置 **SSRF 防护校验**（默认禁止请求云元数据 IP 与未授权内网段）。
   * 数据库中存储的 LLM API Key、Git Token、目标认证凭证必须使用 **AES-256-GCM 加密落盘**，日志与告警推送必须经过**敏感信息自动脱敏管道**。
3. **高内聚单文件约束**：严禁出现超过 800 行的“上帝文件（God File）”。前端页面必须按功能域拆分为原子组件与自定义 Hooks；后端路由层不得包含复杂业务逻辑。
4. **测试驱动验收**：核心状态机（DAG 分叉、任务取消原因追踪）、网络层护栏（范围匹配、只读阻断、熔断器）与 RBAC 鉴权必须具备完整的单元测试覆盖。
5. **一键可部署**：无论架构如何分布式，必须通过 `deploy/docker-compose.yml` 保证开发者和中小团队能够**一条命令拉起完整单机版**（内置默认本地 Runner 与 MinIO/本地存储降级）。

---

## 8. 后续子文档规划（研发路线图）

* **文档 2**：《数据模型、多租户 RBAC 与资产/漏洞工作流规范》
* **文档 3**：《多智能体 DAG 编排、LLM 路由池、经验记忆与 SAST 联动规范》
* **文档 4**：《Go 分布式执行节点、物理级安全网关与 0-Token 剧本引擎规范》
* **文档 5**：《安全 IDE 工作台前端交互架构与组件契约规范》