# NemesisX

面向企业安全团队的人机协同自动化渗透测试与漏洞生命周期管理平台。系统由 **控制面（Python 3.12 / FastAPI）+ 扫描节点（Go 单二进制）+ 安全 IDE 工作台（React）** 三层构成，以 Protobuf（Buf）约束跨语言 gRPC 契约、以 OpenAPI 3.1 生成前端类型化客户端，覆盖「资产梳理 → 任务规划 → 授权范围内的安全验证 → 漏洞确认与证据留痕 → 0-Token 复测与回归」完整闭环。

- 完整设计文档见 [`docs/`](./docs)，开发规范见 [`CLAUDE.md`](./CLAUDE.md)，当前进度见 [`PROJECT_STATE.md`](./PROJECT_STATE.md)。
- 所有主动探测流量仅允许在显式授权的资产范围（Scope）内发起，默认拒绝、作用域外流量在网关层确定性拦截。

---

## 核心能力

| 能力 | 说明 |
| --- | --- |
| 多智能体任务编排 | Strategist / Operator / Verifier / Compactor 四角色协同，基于检查点状态机推进渗透任务，支持预算刹车、停滞检测、取消与分支回溯 |
| 多模型路由池 | 兼容 OpenAI / Anthropic / Gemini / Ollama，三档能力分级、失败重试、熔断降级与调用审计 |
| 经验记忆（RAG） | 任务结束自动脱敏提炼经验，pgvector 语义检索命中相似历史策略并注入规划阶段 |
| 源码风险线索（SAST） | Tree-sitter 解析 Python / Go / Java / TypeScript，提取路由、鉴权拓扑与危险 Sink，生成初始假设 |
| 安全护栏网关 | Go 节点内置本地 MITM 网关：作用域强制（防 DNS Rebinding / SSRF）、操作模式（只读 / 主动验证）、熔断限速、WAF 指纹识别 |
| 隔离执行沙箱 | Docker / Podman 驱动，代理强制指向安全护栏，CPU / 内存 / PID / 只读根文件系统 / TTL 限制 |
| 0-Token 复测脚本 | 将已确认漏洞的证据编译为 NemesisX YAML 复测脚本，确定性回放并三态判定（`STILL_VULNERABLE` / `FIXED` / `INCONCLUSIVE`），无脚本或结论不确定时回退 AI 自适应验证 |
| 实时事件流 | 内存 / NATS JetStream 事件总线，SSE 断点续传（`Last-Event-ID`），驱动工作台实时视图与通知自动广播 |
| 证据与任务包 | 原始 HTTP 流量压缩为证据胶囊存入 S3 / MinIO；支持脱敏 `.nmx` 任务包导出与跨工作空间导入（SHA-256 清单、路径白名单、UUID 重映射） |
| 协作与治理 | 多工作空间租户隔离、RBAC 权限矩阵、AES-256-GCM 凭证库、不可篡改审计日志、六通道通知（飞书 / 钉钉 / 企业微信 / Slack / 邮件 / Webhook） |
| 安全 IDE 工作台 | 攻击路径画布、节点详情与分支回溯、实时 HTTP 流量与重放、沙箱终端、AI 助手侧边提问、离线可用的 Monaco 编辑器 |

---

## 架构总览

```text
                       ┌─────────────────────────────────────────────┐
                       │        Web 安全 IDE 工作台 (React SPA)       │
                       │  总览 / 渗透任务 / 资产库 / 漏洞中心 /       │
                       │  复测脚本库 / 扫描节点 / 系统设置 + 工作台   │
                       └───────────────────┬─────────────────────────┘
                                           │ REST (OpenAPI 3.1) + SSE
                       ┌───────────────────▼─────────────────────────┐
                       │     控制面 Control Plane (FastAPI, Python)   │
                       │  API 层 / RBAC / 凭证库 / 审计               │
                       │  Agent 编排引擎 / LLM 路由 / 记忆 RAG / SAST │
                       │  事件总线 / 通知桥 / 任务包归档              │
                       └──────┬──────────────────────────────┬───────┘
                              │ gRPC (TLS 注册 / mTLS 会话)  │
                              │ 出站连接、心跳保活、流式上传 │
                       ┌──────▼──────────────────────────────▼───────┐
                       │       扫描节点 nemesis-node (Go 单二进制)    │
                       │  Session / 命令分发 / SafetyGateway 安全护栏 │
                       │  MITM 证书 / 作用域 / 操作模式 / 熔断 / WAF  │
                       │  隔离沙箱 / 0-Token 复测引擎 / 证据胶囊      │
                       └───────────────────┬─────────────────────────┘
                                           │ 受控代理流量
                                  被授权目标资产（内网 / 外网）

  基础设施：PostgreSQL 16 + pgvector | NATS JetStream | MinIO (S3)
```

### Agent 架构

控制面内置的事件驱动多智能体编排引擎位于 `services/control-plane/app/engine/`，将「规划 → 执行 → 验证 → 压缩」拆分为职责单一、可独立换模型的角色，每个角色拥有版本化提示词模板（`app/engine/templates/*.v1.md`），每次模型调用均记录审计日志。

#### 1. 五类角色

| 角色 | 默认模型档位 | 职责 | 输入 → 输出 |
| --- | --- | --- | --- |
| **Strategist**（规划者） | `TIER_1_REASONING` | 根据当前检查点状态决定下一步行动意图（继续探测、验证假设、收敛结论等） | 活动目标、工作记忆摘要、近期已执行动作哈希、已发现端点、操作模式、剩余步数、历史经验、可用工具 → 结构化决策（`intent` / `task` 等 JSON） |
| **Operator**（执行者） | `TIER_2_WORKHORSE` | 将 Strategist 给出的任务落地为一次具体工具调用 | 任务、目标、工作记忆摘要、鉴权上下文键名、可用工具 → 工具名与参数 JSON |
| **Verifier**（验证者） | `TIER_1_REASONING` | 对工具执行观测进行判定，确认是否构成有效漏洞及严重级别 | 工具、目标 URL、状态码、是否被网关拦截、证据 SHA-256、响应片段、备注 → 判定结果 JSON，确认后写入漏洞并发布 `finding.confirmed` |
| **Compactor**（压缩者） | `TIER_3_FAST` | 上下文占用达到窗口 70% 时压缩工作记忆，保留目标与关键发现，丢弃冗余过程 | 当前快照、上下文 token、窗口大小、占用比 → 精简后的工作记忆摘要 |
| **SideQuestion**（AI 助手） | 按配置路由 | 回答操作者在工作台发起的旁路提问，只读上下文，不写检查点、不污染主分支 | 问题与当前任务上下文 → 回答文本 |

#### 2. 编排主循环

- **入口**：`Orchestrator.run_engagement()` 运行主分支，`Orchestrator.run_branch()` 运行 Fork 产生的分支（`orchestrator.py` / `orchestrator_lifecycle.py` / `orchestrator_tools.py` / `orchestrator_types.py`）。
- **状态快照**：每步将 `CheckpointStateSnapshot v1.0` 持久化到 `checkpoint_nodes`，包含活动目标、工作记忆摘要、鉴权上下文、已发现端点、已执行动作哈希等；检查点节点类型为 `PLAN`、`TOOL_CALL`、`FINDING_DISCOVERY`、`COMPACTION`、`HUMAN_INTERVENTION`，构成工作台「探索路径」画布的数据源。
- **工具下发**：`RunnerGateway` 通过 `RunnerSessionHub` 将工具调用封装为控制命令，经双向 gRPC 流下发至在线扫描节点执行；超时、取消与结果回调异步处理。内置工具包括 `replay_http`、`execute_playbook`、`execute_tool`、`search_assets`、`memory_search`，并支持 MCP 工具动态注册为 `mcp.<server>.<tool>`。
- **三重刹车**：
  1. 归一化动作哈希连续 3 次无增量 → 判定 `STALLED` 并终止当前分支；
  2. 达到 `max_steps` 或 `max_tokens` 预算 → 优雅收尾并标记原因；
  3. 全局取消 → 向节点广播 `cancel_task` 并落 `CANCELLED`。
- **事件发布**：检查点创建、漏洞发现/确认、任务状态变更实时发布到事件总线，供 SSE、通知桥与前端消费。

#### 3. Fork 与分支回溯

任意检查点均可 Fork 出新分支：`POST /api/v1/engagements/{eid}/checkpoints/{cid}/fork` 支持 `instruction_override` 与 `injected_headers`（合并进 `auth_context`），新建 `HUMAN_INTERVENTION` 类型检查点并在主任务运行中自动并行调度。分支写入资产与漏洞时使用 `INSERT ... ON CONFLICT DO UPDATE` 原子去重。

#### 4. 模型路由池

`ModelRouter`（`llm_router.py` / `llm_providers.py` / `llm_types.py`）统一封装四类供应商适配器；按角色档位与权重选择端点；遇到 429 / 5xx 执行最多 2 次抖动指数退避重试；连续 3 次失败标记 `DEGRADED` 冷却 60 秒并切换备用端点；API Key 从凭证库解密后注入请求；调用明细写入 `llm_invocation_logs`。工作空间可在「系统设置 → 模型路由」中配置端点、测试连通性。

#### 5. 经验记忆（Experiential RAG）

`MemoryDistiller` 在漏洞确认后对来源 URL、域名、IP、邮箱、凭证与长令牌脱敏，写入 `experience_memories`；`MemoryService` 使用 pgvector 余弦距离结合技术栈标签检索 Top-5（相似度阈值 ≥ 0.78，仅限当前工作空间或全局经验），注入 Strategist 提示词并累加引用计数。

#### 6. 源码风险线索（SAST）

`app/sast/` 基于 Tree-sitter 解析 Python、Go、Java、TypeScript：提取路由、鉴权拓扑与 SQL 注入 / 命令执行 / SSRF / 反序列化 Sink，标记 `source=SAST_EXTRACTED` 的资产并注入 `SAST_HYPOTHESIS` 检查点成为 Agent 的初始攻击假设。忽略 `.git`、`node_modules`、`vendor` 等目录，单文件限制 1MB，整库超时 120 秒。

#### 7. 执行与验证闭环

- **安全护栏**：节点侧 `SafetyGateway` 对每次请求执行四重确定性拦截——作用域强制（连接前校验解析后的真实 IP，默认拒绝，防 DNS Rebinding / SSRF）、操作模式（`READ_ONLY` 阻断写方法与 GraphQL mutation；`ACTIVE_VERIFY` 阻断破坏性语句）、按 `(engagement_id, host)` 限速与失败率熔断、WAF 指纹识别。拦截原因通过响应头 `X-Nemesis-Block-Reason` 回传。
- **证据链**：请求/响应原始报文经 gzip 封装为 `application/gzip+http` 证据胶囊，流式上传至对象存储；遥测、网关告警与工具输出经 gRPC 回传并进入事件总线。
- **0-Token 复测与 AI 兜底**：漏洞确认后自动编译 NemesisX YAML 复测脚本，先执行确定性的 0-Token 回放；`auto` 模式下若无可用脚本或结果为 `INCONCLUSIVE` / `ERROR`，则回放证据胶囊请求并交由 Verifier 进行 AI 自适应验证，两种路径均记录 `RetestRun` 并驱动漏洞状态（`FIXED` / `REOPENED` / `CONFIRMED`）。

```text
 事件/命令流向：
  Orchestrator ──publish──▶ EventBus (memory / NATS JetStream)
       │                        │
       │ ControlCommand         ├─▶ SSE  GET /engagements/{eid}/events ─▶ 工作台
       ▼                        └─▶ NotificationBridge ─▶ 通知渠道（按规则与严重度）
  RunnerSessionHub ──gRPC──▶ nemesis-node（SafetyGateway / 沙箱 / 复测）
```

---

## 仓库结构

```text
NemesisX/
├── proto/                                # 跨语言契约（Protobuf / Buf）
│   ├── buf.yaml / buf.gen.yaml
│   └── runner/v1/runner.proto            # EnrollRunner / EstablishSession / UploadEvidence
├── services/
│   ├── control-plane/                    # Python 3.12+ / FastAPI 控制面
│   │   ├── app/
│   │   │   ├── api/                      # REST 路由与 SSE
│   │   │   ├── core/                     # 配置 / 密码与 JWT / AES-256-GCM / RBAC / 错误模型 / PKI
│   │   │   ├── domain/                   # SQLAlchemy 模型 / Schemas / 业务服务 / 资产 DSL
│   │   │   ├── engine/                   # 多智能体编排 / LLM 路由 / 记忆 / 工具 / 复测 / 模型探活
│   │   │   ├── events/                   # 事件总线（内存 + NATS JetStream）
│   │   │   ├── notify/                   # 通知渠道、SSRF 防护、脱敏、事件桥
│   │   │   ├── archive/                  # .nmx 任务包脱敏、打包、校验与恢复
│   │   │   ├── playbook/                 # 复测脚本编译器
│   │   │   ├── sast/                     # Tree-sitter 源码分析
│   │   │   ├── infra/                    # 数据库/仓储、gRPC 服务、Runner Hub、证据存储
│   │   │   └── gen/                      # buf 生成产物（禁止手改）
│   │   ├── migrations/                   # Alembic 迁移（UUIDv7、pgvector HNSW、审计不可变触发器）
│   │   ├── scripts/                      # OpenAPI 导出、容器入口脚本
│   │   ├── tests/                        # 单测 + 真实 PostgreSQL / NATS / gRPC 集成测试
│   │   └── Dockerfile
│   └── execution-node/                   # Go 1.23+ 单二进制 nemesis-node
│       ├── cmd/nemesis-node/
│       ├── internal/                     # runner / gateway / sandbox / replay / config / health
│       ├── gen/runner/v1/                # buf 生成产物（禁止手改）
│       └── Dockerfile
├── web/                                  # React 19 + Vite 6 + Tailwind v4 安全 IDE 工作台
│   ├── src/
│   │   ├── api/                          # fetch 封装 + OpenAPI 生成类型
│   │   ├── components/                   # 应用壳、抽屉、基础 UI 组件、离线 Monaco 封装
│   │   ├── features/                     # auth / dashboard / engagements / assets / findings /
│   │   │                                 # playbooks / runners / settings / workbench
│   │   ├── lib/                          # SSE 解析、枚举与中文标签、权限、脱敏 Markdown
│   │   ├── routes/  stores/  styles/
│   │   └── test/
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

## 快速开始

### 方式一：全栈一键启动（Docker Compose，推荐体验）

前置：Docker 与 Docker Compose v2。

```bash
cp deploy/.env.example deploy/.env
# 首次启动前建议按需修改 deploy/.env 中的密钥与端口；本地默认值可直接运行
docker compose -f deploy/docker-compose.yml --env-file deploy/.env --profile full up -d --build
docker compose -f deploy/docker-compose.yml --env-file deploy/.env --profile full ps
```

启动后包含：PostgreSQL 16 + pgvector、NATS JetStream、MinIO、控制面（内嵌 gRPC 与事件总线）、默认扫描节点（自动注册）、Web（Nginx 托管 SPA 并代理 `/api` 与 SSE）。

| 服务 | 默认地址 |
| --- | --- |
| Web 工作台 | `http://localhost:8080` |
| 控制面 API / 文档 | `http://localhost:8000`（Swagger `/docs`） |
| 节点接入（TLS） | `localhost:7443` |
| 节点会话与上传（mTLS） | `localhost:7444` |
| PostgreSQL | `localhost:5432` |
| NATS JetStream / 监控 | `nats://localhost:4222` / `http://localhost:8222` |
| MinIO API / 控制台 | `http://localhost:9000` / `http://localhost:9001` |

**首次初始化**：系统首个注册账号自动成为系统管理员。打开 `http://localhost:8080/login` 切换到注册，完成注册后自动登录；随后在「系统设置 → 工作区」创建工作空间，在「系统设置 → 凭证管理」录入模型 API Key，并在「系统设置 → 模型路由」添加端点并测试连接。容器默认不包含任何模型密钥。

停止与清理：

```bash
docker compose -f deploy/docker-compose.yml --env-file deploy/.env --profile full down      # 保留数据
docker compose -f deploy/docker-compose.yml --env-file deploy/.env --profile full down -v   # 清除数据卷
```

### 方式二：本地开发

前置：Docker、Python ≥ 3.12、Go ≥ 1.23、Node ≥ 22、`buf`（`npm i -g @bufbuild/buf`）。

```bash
# 1) 仅启动基础设施（PostgreSQL / NATS / MinIO）
cp deploy/.env.example deploy/.env
docker compose -f deploy/docker-compose.yml --env-file deploy/.env up -d

# 2) 控制面
cd services/control-plane
python -m venv .venv
.venv/Scripts/python.exe -m pip install -e ".[dev]"      # Linux/macOS 使用 .venv/bin/python
.venv/Scripts/python.exe -m alembic upgrade head
.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# 3) 扫描节点（可选，用于真实执行）
cd services/execution-node
go build -o bin/nemesis-node ./cmd/nemesis-node
./bin/nemesis-node --mode all --health-addr 127.0.0.1:8081

# 4) Web 工作台（/api 代理到 127.0.0.1:8000）
cd web && npm install && npm run dev                     # http://127.0.0.1:5173
```

> 若无法访问 pypi.org，可追加 `-i https://mirrors.aliyun.com/pypi/simple --trusted-host mirrors.aliyun.com`；容器构建默认使用清华 PyPI 镜像，可通过构建参数覆盖。

本地联调时建议为控制面开启 `EVENT_BUS=auto`（NATS 不可达自动回退内存总线）与 `GRPC_EMBED_ENABLED=true`（单进程共享 Session Hub 与事件总线）。

### 内网独立部署扫描节点

隔离内网主机只需能出站访问控制面的 `7443` / `7444`：

```bash
# 1) 获取控制面 CA 证书
docker cp nemesisx-control-plane:/app/data/pki/control-plane-ca.crt ./control-plane-ca.crt

# 2) 在「扫描节点」页生成一次性节点接入密钥（或使用 deploy/.env 中的 RUNNER_AUTO_BOOTSTRAP_TOKEN）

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

跨主机接入需在 `deploy/.env` 设置 `GRPC_ADVERTISE_HOST=<控制面可达 IP 或域名>` 与 `GRPC_TLS_EXTRA_SANS=<同一地址>,control-plane,localhost,127.0.0.1`，确保通告的 mTLS 地址位于服务端证书 SAN 中。节点的沙箱工具执行依赖本机 `docker` / `podman` CLI（可配 gVisor `--sandbox-runtime-class runsc`）。

---

## 安全设计要点

- **认证与会话**：Argon2id 口令哈希；HS256 JWT 默认有效期 24 小时（`ACCESS_TOKEN_EXPIRE_MINUTES=1440`）；登录失败统一文案并执行等时校验；前端对已认证请求的 401 自动清理会话并跳回登录页，登录后返回原页面。
- **凭证保护**：凭证库采用 AES-256-GCM（`enc:v1:` 前缀，随机 96-bit nonce），明文仅在显式揭示接口返回并写入审计；节点接入密钥仅存 SHA-256；LLM 端点 API Key 可加密入库或以临时值探活。
- **租户隔离与权限**：仓储层强制附加 `workspace_id` 与软删除条件，非成员访问统一返回 404；RBAC 权限矩阵同时镜像到前端 `<RequirePermission />`；`SYSTEM_ADMIN` 全局放行但操作留痕。
- **审计不可篡改**：关键操作同事务写入 `audit_logs`，数据库触发器 `trg_audit_logs_immutable` 拒绝 UPDATE / DELETE，快照自动脱敏。
- **节点安全**：扫描节点只发起出站连接，首次注册经 CSR 签发客户端证书，会话与证据上传走双向 TLS；网关四重拦截与响应头拦截原因可追溯。
- **通知与归档**：Webhook / 通知渠道在保存与投递时均做 SSRF 校验（解析全部 IP，连接固定解析地址并携带正确的 Host / SNI）；通知正文脱敏；`.nmx` 任务包脱敏导出，导入时校验路径、大小与逐文件 SHA-256。
- **生产保护**：`APP_ENV=production` 时若仍使用开发默认 JWT 或 Vault 密钥，应用拒绝启动。

---

## 主要 API 与契约

- 统一响应信封 `{"data": ..., "meta": {"request_id": ..., "pagination": ...}}`；错误遵循 RFC 9457 `application/problem+json`，`X-Request-ID` 贯穿请求与日志。
- 接口分组：`/auth`、`/workspaces`（成员、凭证、资产、漏洞、复测、脚本、扫描节点、模型路由、通知渠道、审计、总览、任务包恢复）、`/engagements`（创建/控制/检查点/Fork/事件流/重放/归档/侧边提问）、`/findings`、`/playbooks`、`/runners`、`/llm-endpoints`、`/notification-channels`。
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
| M5 | 通知自动广播、任务包恢复回写对象存储、Monaco 离线打包、全栈容器化 | 本次提交 |
| M6 | 交互体验升级：登录态自动处理、抽屉式配置、表单去极客化、界面文案统一 | 本次提交 |

## 文档

- [`docs/01-architecture-and-tech-stack.md`](./docs/01-architecture-and-tech-stack.md)：总体架构与技术栈
- [`docs/02-data-model-rbac-and-workflows.md`](./docs/02-data-model-rbac-and-workflows.md)：数据模型、RBAC 与业务流程
- [`docs/03-agent-dag-llm-router-and-sast.md`](./docs/03-agent-dag-llm-router-and-sast.md)：Agent DAG、LLM 路由与 SAST
- [`docs/04-execution-node-gateway-and-playbook.md`](./docs/04-execution-node-gateway-and-playbook.md)：执行节点、安全护栏与复测脚本
- [`docs/05-frontend-ide-workbench-and-contracts.md`](./docs/05-frontend-ide-workbench-and-contracts.md)：前端工作台与契约
