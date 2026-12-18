# CLAUDE.md — NemesisX 研发总控规则与分阶段开发指南

> 本文档是 **NemesisX** Monorepo 根目录的最高工程执行指南。所有 Coding AI（Claude Code / Cursor 等）在本仓库中编写、重构或审查代码时，**必须**严格遵守本文档与 `docs/` 目录下的全部规范。

---

## 1. 必读规范文档索引（Single Source of Truth）

在开始任何模块的开发前，必须先阅读对应的规范文档，严禁凭空臆造字段名、枚举值或接口路径：

1. `docs/01-architecture-and-tech-stack.md` — 全局三层架构、领域统一语言、技术栈与 Monorepo 目录规范。
2. `docs/02-data-model-rbac-and-workflows.md` — PostgreSQL + `pgvector` 数据模型、多租户 RBAC、资产 DSL、漏洞状态机与 REST/SSE 契约。
3. `docs/03-agent-dag-llm-router-and-sast.md` — 多智能体四角色 DAG 编排、检查点分叉、LLM 路由池、经验库与 Tree-sitter SAST 联动。
4. `docs/04-execution-node-gateway-and-playbook.md` — Go 单二进制 `nemesis-node`、mTLS gRPC 穿透、物理级安全网关与 0-Token 剧本引擎。
5. `docs/05-frontend-ide-workbench-and-contracts.md` — React 19 + Vite 安全 IDE 工作台、XYFlow 拓扑画布、Monaco 编辑器与 SSE 状态管理。

---

## 2. 不可妥协的工程红线（Hard Constraints）

### 2.1 原创性与领域语言一致性
* 严格使用 `Workspace`、`Engagement`、`Runner`、`SafetyGateway`、`CheckpointNode`、`Playbook`、`EvidenceCapsule` 等领域术语。
* 所有智能体 System Prompt 必须以版本化模板独立编写，简洁、结构化，严禁照搬第三方开源安全工具的提示词或包名。

### 2.2 契约优先与强类型（Contract-First & Strict Typing）
* **跨服务通信**：涉及控制面与 Go Runner 的通信变更，必须先修改 `proto/runner/v1/runner.proto` 并执行 `buf generate`，再编写业务逻辑。
* **前后端通信**：后端 FastAPI 自动导出 OpenAPI 3.1 Schema，前端 `web/src/api/` 必须由 OpenAPI 生成强类型客户端，禁止手写散落的 `fetch` 与 `any`。
* **Python (`services/control-plane/`)**：100% 类型注解，必须通过 `ruff check` 与 `mypy --strict`（或项目配置级别）。
* **Go (`services/execution-node/`)**：必须通过 `golangci-lint` 与 `go test -race ./...`。
* **TypeScript (`web/`)**：`tsconfig.json` 强制 `strict: true`，严禁使用 `any` 与 `@ts-ignore`。

### 2.3 安全内生原则（Security by Design）
* **强租户隔离**：除系统级表外，所有 Repository 查询必须强制携带 `workspace_id` 过滤条件。
* **密文落盘**：所有 API Key、Git Token、目标认证凭证与 Webhook 密钥必须经 `AES-256-GCM` 加密为 `enc:v1:<base64>` 后存库，严禁明文打印至日志。
* **SSRF 与 DNS Rebinding 防护**：外部资产同步、Webhook 通知与 `SafetyGateway` 拨号前必须校验解析后的真实 IP，默认拦截回环、私有网段与云元数据地址（`169.254.169.254`）。
* **前端防 XSS**：所有 Markdown（漏洞描述、修复建议、AI 侧边回答）渲染必须经过 `DOMPurify` 净化，严禁裸用 `dangerouslySetInnerHTML`。

### 2.4 反“上帝文件”与测试驱动
* **单文件行数上限**：任何 `.py`、`.go`、`.tsx`、`.ts` 文件原则上不超过 **600 行**（绝对红线 **800 行**），超出必须按职责拆分子模块或自定义 Hooks。
* **核心逻辑必测**：RBAC 权限守卫、资产 DSL AST 解析器、DAG 分叉与防死循环刹车、Go 网关四重物理防线（Scope / ReadOnly / CircuitBreaker / WAF）以及 Playbook 断言引擎，**必须先写或同步编写单元测试**，测试不通过不得进入下一阶段。

---

## 3. 分阶段开发路线图（Phased Milestones）

Coding AI 必须严格按以下 **6 个 Milestone** 顺序推进，**每次只聚焦一个 Milestone（或其中的单个子任务）**，完成并通过验收标准后再推进下一阶段。

### Milestone 0：Monorepo 脚手架、契约与本地基础设施
* **目标**：搭建可一键启动的开发环境与跨语言构建流水线。
* **交付物**：
  * 初始化 `proto/`（`buf.yaml`、`buf.gen.yaml`、`runner/v1/runner.proto`）并打通 Go/Python 代码生成。
  * 初始化 `services/control-plane/`（`pyproject.toml`、FastAPI 骨架、健康检查、Alembic 配置）。
  * 初始化 `services/execution-node/`（`go.mod`、`cmd/nemesis-node/main.go` CLI 骨架）。
  * 初始化 `web/`（Vite 6 + React 19 + Tailwind CSS v4 + TanStack Router/Query + Zustand）。
  * 编写 `deploy/docker-compose.yml`（拉起 PostgreSQL 16 + `pgvector`、NATS JetStream、MinIO）。
* **验收标准**：`docker compose up -d` 正常启动；三端骨架分别可编译/启动且 `healthz` 返回 200。

### Milestone 1：数据模型、认证、多租户 RBAC 与资产 DSL
* **目标**：夯实控制面数据底座与安全边界（严格对照 `docs/02`）。
* **交付物**：
  * SQLAlchemy 2.0 异步模型与初始 Alembic 迁移（覆盖全部核心表，主键 UUIDv7）。
  * Argon2id 登录认证、JWT 签发、AES-256-GCM `SecretVault` 服务与不可篡改 `audit_logs`。
  * RBAC 依赖注入中间件（`require_permission`）与工作空间成员管理 API。
  * 资产管理 CRUD、安全 AST 资产检索 DSL 编译器及单元测试。
* **验收标准**：通过多租户越权（IDOR）隔离测试、RBAC 权限矩阵测试与 DSL 注入/深度限制单元测试。

### Milestone 2：Go 分布式执行面与物理级安全网关
* **目标**：打造单二进制 `nemesis-node` 与核心网络护栏（严格对照 `docs/04`）。
* **交付物**：
  * `RunnerControlService`（mTLS 反向注册、`Bootstrap Token` 换证、双向控制流 `EstablishSession`、流式证据上传 `UploadEvidence`）。
  * `internal/gateway/`：HTTPS MITM 动态签发、四重物理防线（Scope Enforcer + 防 DNS Rebinding、ReadOnly 模式拦截、自适应熔断器、WAF 感知器）与遥测批处理。
  * `internal/sandbox/`：Docker/Podman 沙箱容器管理，强制网络劫持至 `SafetyGateway` 与资源配额。
  * `internal/replay/`：0-Token `NemesisX YAML` Playbook 执行器与三态结果判定。
* **验收标准**：`go test -race ./...` 全绿；端到端验证越界域名被网关返回 `403 OUT_OF_SCOPE`、`READ_ONLY` 模式阻断 `POST`、Playbook 0-Token 复测正常产出三态结果。

### Milestone 3：控制面 AI 引擎、DAG 时间旅行与灰盒 SAST
* **目标**：实现多智能体编排大脑与核心超越特性（严格对照 `docs/03`）。
* **交付物**：
  * `ModelRouter`（分级路由、指数退避重试、健康冷却摘除、`llm_invocation_logs` 审计）。
  * `Orchestrator`：四角色（`Strategist`/`Operator`/`Verifier`/`Compactor`）DAG 状态机、防死循环三重刹车、`CheckpointNode` 持久化与 `Fork` 分支并行调度。
  * 侧边提问（`side_questions`）只读通道与渐进式上下文压缩。
  * `MemoryDistiller` 与 `pgvector` 跨任务经验 RAG 检索。
  * `app/sast/`：Tree-sitter 多语言路由/鉴权/Sink 提取器与防 OOM 边界控制。
  * `PlaybookCompiler`（漏洞确认后自动编译 YAML 剧本）与多渠道告警通知服务（含脱敏与 SSRF 校验）。
* **验收标准**：使用 Mock LLM 与 Mock Runner 跑通“SAST 假设注入 -> 探索 -> Fork 分支 -> 发现漏洞 -> 确认并自动编译 Playbook”全链路集成测试。

### Milestone 4：安全 IDE 工作台前端（Workbench）
* **目标**：构建高交互客户端安全 IDE（严格对照 `docs/05`）。
* **交付物**：
  * 由 OpenAPI 自动生成 `web/src/api/` 强类型客户端。
  * 全局框架（56px Activity Bar + 48px Topbar + 工作空间切换 + `Cmd+K` 命令面板 + RBAC 权限守卫）。
  * 核心工作台 `/engagements/:eid`：`Allotment` 三栏分屏、`XYFlow` 攻击路径画布（含自定义节点与右键 Fork 弹窗）、右侧 `Monaco` 流量重放/源码检视器、底部虚拟滚动实时流量瀑布流与侧边提问抽屉。
  * 资产库（含 `<AssetDslInput />`）、漏洞中心、剧本库（含 `<PlaybookEditor />`）、Runner 节点与系统设置页。
* **验收标准**：`npm run typecheck && npm run build` 零错误；所有单文件不超过 600 行；SSE 断线重连与实时画布增量更新验证通过。

### Milestone 5：战役归档、端到端联调与一键部署
* **目标**：打通全栈闭环与生产级交付体验。
* **交付物**：
  * `.nmx` 战役归档导出（强制凭证脱敏）与跨工作空间导入恢复（SHA-256 校验）。
  * 完善 `deploy/docker-compose.yml` 一键单机全栈启动（控制面 + 默认本地 `nemesis-node` + 前端静态托管 + PG/NATS/MinIO）。
  * 端到端冒烟测试（针对本地靶场完成一次完整的灰盒/黑盒评估、Fork 干预与 0-Token 复测）。

---

## 4. Coding AI 协作工作流规范

1. **先计划再编码**：在修改超过 3 个文件前，先列出变更文件清单与核心接口设计，确认符合 `docs/` 规范后再动手。
2. **小步提交与自检**：每完成一个子模块，立即运行对应的 linter 与单元测试（Python: `pytest` / `ruff` / `mypy`；Go: `go test -race ./...`；Web: `npm run typecheck`），禁止带着报错进入下一步。
3. **遇到规范歧义时**：优先以 `docs/02`（数据模型）和 `proto/`（跨服务契约）为准；若发现文档间存在未覆盖的边界条件，先在回复中指出并提出最小化设计方案，不要静默偏离架构。