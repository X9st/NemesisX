# NemesisX

面向企业级安全团队的人机协同自动化渗透测试与漏洞生命周期管理平台 —— **控制面（Python / FastAPI）+ 执行面（Go）+ 安全 IDE 工作台（React）** 三层事件驱动架构，跨服务契约由 Protobuf（Buf）与 OpenAPI 3.1 强制约束。

> 全部设计与开发规范见 [`CLAUDE.md`](./CLAUDE.md) 与 [`docs/`](./docs)。当前进度：**Milestone 0（`2b403ca`）、Milestone 1（`9bc65f2`）、Milestone 2（`ed061b5`）、Milestone 3（`7712ae9`）已提交；Milestone 4（实时事件流、全量业务闭环与安全 IDE 前端工作台）已实现，待验收**。

## 仓库结构

```text
nemesisx/
├── proto/                          # 跨语言契约（Protobuf / Buf）
│   ├── buf.yaml                    # v2 模块配置 + lint/breaking 规则
│   ├── buf.gen.yaml                # Go / Python 远端插件代码生成
│   └── runner/v1/runner.proto      # RunnerControlService（EnrollRunner / EstablishSession / UploadEvidence）
├── services/
│   ├── control-plane/              # Python 3.12+ / FastAPI 控制面
│   │   ├── app/
│   │   │   ├── api/                # /healthz、/meta、auth、workspaces、members、secrets、assets、audit-logs + RBAC 依赖
│   │   │   ├── core/               # 配置 / Argon2id & JWT / AES-256-GCM / RBAC 矩阵 / RFC 9457 错误 / 信封
│   │   │   ├── domain/             # 22 张表的 SQLAlchemy 模型、Pydantic Schemas、业务服务、资产 DSL
│   │   │   ├── infra/              # 异步引擎与会话、TenantRepository 租户仓储
│   │   │   └── gen/                # buf generate 产物（禁止手改）
│   │   ├── migrations/             # Alembic 首版迁移（0001_m1_schema，含 pgvector HNSW 与审计不可变触发器）
│   │   └── tests/                  # 单元 + 真实 PostgreSQL 集成测试
│   └── execution-node/             # Go 1.23+ 单二进制 nemesis-node
│       ├── cmd/nemesis-node/       # CLI：--mode / --health-addr / --control-plane-addr / --version
│       ├── gen/runner/v1/          # buf generate 产物（禁止手改）
│       └── internal/               # config / health / buildinfo + 各子系统包占位
├── web/                            # React 19 + Vite 6 + Tailwind v4 安全 IDE 工作台
│   └── src/                        # api（OpenAPI 生成类型）/ components / features（工作台、资产、漏洞、剧本…）/ routes / stores / styles
├── deploy/
│   ├── docker-compose.yml          # PostgreSQL 16 + pgvector / NATS JetStream / MinIO
│   └── .env.example
└── scripts/selfcheck.sh            # Milestone 0 一键自检
```

## 快速开始

前置：Docker + Docker Compose、Python ≥ 3.12、Go ≥ 1.23、Node ≥ 22 / npm、`buf`（`npm i -g @bufbuild/buf`）。

### 1. 本地基础设施

```bash
cp deploy/.env.example deploy/.env
docker compose -f deploy/docker-compose.yml up -d
docker compose -f deploy/docker-compose.yml ps    # 等待 postgres/nats/minio 变为 healthy
```

> `minio-init` 是执行完即退出的一次性容器（`Exited (0)`），因此这里不用 `--wait`。

- PostgreSQL 16 + pgvector → `localhost:5432`（`nemesisx` / `nemesisx` / 库 `nemesisx`）
- NATS JetStream → `localhost:4222`，监控 `http://localhost:8222/healthz`
- MinIO S3 → `http://localhost:9000`（控制台 `:9001`），自动创建 `nemesisx-evidence` 桶

停止：`docker compose -f deploy/docker-compose.yml down`（加 `-v` 才会清数据卷）。

> 说明：上游 `minio/minio` 与 `minio/mc` 镜像已不在 Docker Hub 提供，compose 改用 Chainguard 构建的 `cgr.dev/chainguard/minio` 与 `minio-client` 并按 digest 锁定，S3 接口契约不变。

### 2. 控制面（FastAPI）

```bash
cd services/control-plane
python -m venv .venv
.venv/Scripts/python.exe -m pip install -e ".[dev]"     # Linux/macOS: .venv/bin/python
# 若 pypi.org 不可达，可加镜像：-i https://mirrors.aliyun.com/pypi/simple --trusted-host mirrors.aliyun.com
.venv/Scripts/python.exe -m alembic upgrade head        # 建表（需 PostgreSQL 已启动）
.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

验证：`curl http://127.0.0.1:8000/healthz` → `{"status":"ok","service":"nemesisx-control-plane","version":"0.1.0"}`

测试（使用 compose 中真实 PostgreSQL 16 + pgvector，自动重建 `nemesisx_test` 库并执行 `alembic upgrade head`）：

```bash
cd services/control-plane
.venv/Scripts/python.exe -m pytest -q
```

### 3. 执行节点（Go）

```bash
cd services/execution-node
go build -o bin/nemesis-node ./cmd/nemesis-node
./bin/nemesis-node --mode all --health-addr 127.0.0.1:8081
```

验证：`curl http://127.0.0.1:8081/healthz` → `{"status":"ok","service":"nemesisx-node",...}`

模式：`--mode all`（Runner + Gateway + Playbook）、`runner`、`gateway`。里程碑 0 仅提供 CLI 与本地管理端口，gRPC 会话与网关在 M2 接入。

### 4. Web 工作台

```bash
cd web
npm install
npm run dev        # http://127.0.0.1:5173 ，/api 代理到 127.0.0.1:8000
```

验证：`curl http://127.0.0.1:5173/healthz` → `{"status":"ok","service":"nemesisx-web"}`

## Milestone 1 API 一览（`/api/v1`）

统一响应信封 `{"data": ..., "meta": {"request_id": ..., "pagination": ...}}`；错误为 RFC 9457 `application/problem+json`，`X-Request-ID` 贯穿请求与日志。

| 方法与路径 | 权限 | 说明 |
| --- | --- | --- |
| `POST /auth/register` | 公开 | 注册；首个注册用户自动成为 `SYSTEM_ADMIN`，返回 JWT |
| `POST /auth/login` / `GET /auth/me` | 公开 / 登录 | Argon2id 校验签发 JWT / 当前用户 |
| `GET, POST /workspaces`；`GET, PATCH, DELETE /workspaces/{wid}` | 登录 / 对应工作空间角色 | 工作空间 CRUD（软删除），创建者成为 `WORKSPACE_OWNER` |
| `GET, POST /workspaces/{wid}/members`；`PATCH, DELETE /workspaces/{wid}/members/{uid}` | `member:read` / `workspace:manage_members` | 成员与角色管理；禁止降级或移除最后一名 Owner |
| `POST, GET /workspaces/{wid}/secrets`；`GET, DELETE /workspaces/{wid}/secrets/{sid}`；`POST .../reveal` | `vault:manage_secrets`（仅 Owner / 系统管理员） | Secret Vault 加密存取，明文仅 reveal 返回并写审计 |
| `POST /workspaces/{wid}/assets`、`GET .../assets/{aid}` | `asset:write` / `asset:read` | 资产创建与查询 |
| `POST /workspaces/{wid}/assets/query` | `asset:read` | 资产 DSL 检索（AST 编译为参数化 SQL，深度 ≤6、条件 ≤20） |
| `GET /workspaces/{wid}/audit-logs` | `audit:read` | 只读审计日志（数据库触发器禁止 UPDATE/DELETE） |

安全要点：
- **密码**：Argon2id（64 MiB / 3 轮 / 4 并行）；登录失败统一 401 文案并执行等时校验。
- **密文落盘**：Secret Vault 使用 AES-256-GCM，每次加密随机 96-bit nonce，存储为 `enc:v1:<base64url(nonce‖ciphertext‖tag)>`，不可解密/篡改时拒绝。
- **租户隔离**：`TenantRepository` 在仓储层强制附加 `workspace_id` 与 `deleted_at IS NULL`；非成员访问工作空间资源统一返回 404（不泄露存在性）。
- **RBAC**：`require_permission(...)` 依赖按 `docs/02 §2.2` 权限矩阵判定；`SYSTEM_ADMIN` 全局放行。
- **审计**：`workspace.*`、`member.*`、`vault.secret.*`、`asset.created` 写入 `audit_logs`（同事务），快照自动脱敏；触发器 `trg_audit_logs_immutable` 拒绝任何 UPDATE/DELETE。
- **生产保护**：`APP_ENV=production` 时若仍使用开发用 JWT / Vault 密钥，应用启动即失败。

## Protobuf 契约与代码生成

```bash
cd proto
buf lint          # 必须 0 错误
buf generate      # 需要联网访问 buf.build 远端插件
```

产物：

| 语言 | 输出路径 | 消费方 |
| --- | --- | --- |
| Go | `services/execution-node/gen/runner/v1/runner.pb.go`、`runner_grpc.pb.go` | `github.com/X9st/NemesisX/services/execution-node/gen/runner/v1` |
| Python | `services/control-plane/app/gen/runner/v1/runner_pb2.py`、`runner_pb2_grpc.py` | `from app.gen.runner.v1 import runner_pb2, runner_pb2_grpc` |

- 契约源：`proto/runner/v1/runner.proto`（`EnrollRunner`、`EstablishSession`、`UploadEvidence` 三个 RPC；命令与事件 `oneof` 与 `docs/04` 对齐）。
- 生成代码禁止手改；变更契约先改 `.proto` 再重新生成。
- Python 生成桩需要 `protobuf` 运行时与生成器版本匹配（当前生成器为 Protobuf Python 7.x）。

## Milestone 2：分布式执行节点、安全网关与 0-Token 剧本

### 控制面（Python）

- `app/core/pki.py`：根 CA 与 gRPC 服务端证书（持久化于 `PKI_DIR`），按节点 CSR 签发 ClientAuth 证书（CN=runner_id，SHA-256 指纹入库 `runner_nodes.cert_fingerprint`）。
- `app/infra/runner_grpc.py`：
  - 监听 **两个端口**：`GRPC_PORT`（默认 7443）仅做服务端 TLS，用于 `EnrollRunner` 用一次性 `Bootstrap Token` 换取客户端证书；证书签发成功后返回 `control_plane_endpoint` 指向 **mTLS 端口 `GRPC_PORT+1`（默认 7444）**，`EstablishSession` / `UploadEvidence` 在该端口由 TLS 层强制校验客户端证书。
  - `EstablishSession`：心跳落库 `runner_nodes`（labels、metrics、last_heartbeat_at、ONLINE/OFFLINE）、转发遥测/告警/任务完成/重放结果并支持向节点下发 `ControlCommand`；gRPC keepalive 及时感知节点掉线。
  - `UploadEvidence`：分片流式接收（≤64 MiB），校验末片 SHA-256 后写入本地或 MinIO/S3（`EvidenceStore`），对象键 `<engagement_id>/<evidence_id>.gz`。
- `app/infra/evidence_store.py`：`LocalEvidenceStore`（开发/测试降级）与 `S3EvidenceStore`（MinIO SDK，`EVIDENCE_BACKEND=s3` 默认）。
- `app/grpc_main.py`：独立启动 gRPC 网关：`.venv/Scripts/python.exe -m app.grpc_main`。

### 执行节点 `nemesis-node`（Go）

```bash
cd services/execution-node
go build -o bin/nemesis-node ./cmd/nemesis-node
./bin/nemesis-node --mode all \
  --health-addr 127.0.0.1:8081 \
  --control-plane-addr 127.0.0.1:7443 \
  --ca-cert ../control-plane/data/pki/control-plane-ca.crt \
  --state-dir ./state --bootstrap-token <TOKEN> \
  --runner-name edge-01 --labels zone=intranet,cap=docker,region=ap-east \
  --gateway-addr 127.0.0.1:8080
```

- `internal/runner`：纯出站 mTLS（ECDSA P-256 CSR 注册 → 持久化证书 → `EstablishSession` 双向流，心跳 10s 可配）+ 命令分发（`sync_policy` / `execute_tool` / `execute_playbook` / `replay_http` / `cancel_task`）与 `UploadEvidence` 分片上传。
- `internal/gateway`：
  - 本地根 CA + 内存 LRU 动态签发 HTTPS MITM 叶证书（`gateway-ca.crt` 落盘供沙箱/客户端信任）。
  - 四重确定性拦截：`ScopeEnforcer`（CIDR / 域名通配符 / URL 正则 / 端口，**DENY 优先**、默认拒绝，`net.Dialer.Control` 在连接前校验解析后的真实 IP，私有/回环/链路本地/元数据地址无显式 ALLOW CIDR 一律拒绝 → 防 DNS Rebinding/SSRF）；`OperationGuard`（`READ_ONLY` 阻断 `POST/PUT/DELETE/PATCH` 及 GraphQL mutation，支持白名单路径；`ACTIVE_VERIFY` 阻断 `DROP TABLE` 等破坏特征）；`CircuitBreakers`（按 `(engagement_id, host)` 令牌桶限速 + 10s 滑动窗口失败率熔断，触发 `TARGET_DEGRADED`）；`WAFSentinel`（Cloudflare/AWS/Aliyun/ModSecurity/Imperva/Akamai/F5 指纹，重复命中触发 `WAF_DETECTED`）。
  - 拦截响应：`403/429/503` + `X-Nemesis-Block-Reason: OUT_OF_SCOPE | READ_ONLY_BLOCKED | DESTRUCTIVE_BLOCKED | CIRCUIT_OPEN | RATE_LIMITED | NO_POLICY`。
  - 遥测按批回传 `TrafficTelemetryBatch`；原始 HTTP 报文（上限 10MB、超出截断标记）gzip 为 `application/gzip+http` 证据胶囊，经 `UploadEvidence` 回传。
- `internal/sandbox`：`SandboxProvider` 接口 + Docker/Podman CLI 驱动（可选 `--sandbox-runtime-class runsc` gVisor），强制 `HTTP_PROXY/HTTPS_PROXY/ALL_PROXY/SSL_CERT_FILE/NODE_EXTRA_CA_CERTS` 指向 SafetyGateway，CPU/内存/PIDs 限制、只读根文件系统、`/tmp` tmpfs、TTL 超时与 `CancelTaskCommand` 强制清理。
- `internal/replay`：`NemesisX Playbook YAML` 解析、变量替换（`target.*` / `vault.*` / 自定义变量）、JSONPath 提取、断言（`status_code` / `jsonpath_exists` / `body_not_contains`）；所有请求强制走 SafetyGateway，输出三态：`STILL_VULNERABLE`（前置通过 + 核心断言全通过）、`FIXED`（前置通过 + 核心断言在有效 HTTP 响应上失败）、`INCONCLUSIVE`（前置失败 / 传输错误 / 网关拦截 / 核心 5xx）。

> 安全上下文约定：代理请求可通过 `X-Nemesis-Engagement-Id` / `X-Nemesis-Checkpoint-Id` 请求头或 `Proxy-Authorization: Basic <engagement_id>:<checkpoint_node_id>` 绑定战役上下文；未同步任何策略时网关 fail-closed（`403 NO_POLICY`），最近一次同步的策略作为默认策略。

## Milestone 3：多智能体 DAG 编排、LLM 路由池、经验记忆与 SAST

- **LLM 路由池** `app/engine/llm_router.py` + `llm_providers.py` + `llm_types.py`：OpenAI 兼容 / Anthropic / Gemini / Ollama 四种适配器；按 `TIER_1_REASONING` / `TIER_2_WORKHORSE` / `TIER_3_FAST` 分级与权重路由；滑动窗口错误率与 P95 延迟统计；429/5xx 抖动指数退避最多重试 2 次；连续 3 次失败标记 `DEGRADED` 冷却 60s 并自动切换备用端点，冷却后可恢复；每次调用写入 `llm_invocation_logs`（API Key 从 Secret Vault 解密注入）。无静态端点时从 `llm_endpoints` 读取工作空间/全局端点。
- **四角色编排** `app/engine/orchestrator.py`（+ `orchestrator_tools.py` / `orchestrator_lifecycle.py`）、`roles.py`、`templates/*.v1.md`、`state.py`：`Strategist`(T1) → `Operator`(T2) → `Verifier`(T1) / `Compactor`(T3) 独立版本化模板；`CheckpointStateSnapshot` v1.0 持久化到 `checkpoint_nodes`；工具通过 `RunnerGateway`/`hub` 以 `ControlCommand` 异步下发 Go Runner（超时回调与取消）；70% 上下文窗口自动触发 `Compactor`；三重刹车：归一化动作哈希连续 3 次无增量 → `STALLED`、`max_steps`/`max_tokens` → 优雅收尾（`MAX_STEPS_EXCEEDED` / `TOKEN_BUDGET_EXCEEDED`）、全局取消 → 广播 `CONTROL cancel_task` 并落 `CANCELLED`。
- **Fork / 侧边提问 API**：`POST /api/v1/engagements/{eid}/checkpoints/{cid}/fork`（`instruction_override` + `injected_headers` 合并进 `auth_context`，新建 `HUMAN_INTERVENTION` 分支，运行中战役自动并行调度）；`POST /api/v1/engagements/{eid}/side-questions`（独立 `side_questions` 表，只读通道，不写 `checkpoint_nodes`、不污染主分支）；并配套 `POST /workspaces/{wid}/engagements`、`GET /engagements/{eid}`、`POST /engagements/{eid}/control`、`GET /engagements/{eid}/checkpoints`、`PATCH /findings/{fid}/status`（状态机 + `CONFIRMED` 自动触发编译与记忆提炼）。并发写入资产/漏洞使用 PostgreSQL `INSERT ... ON CONFLICT DO UPDATE` 原子去重。
- **Experiential RAG** `app/engine/memory.py`：`MemoryDistiller` 脱敏（URL/域名/IP/邮箱/凭证/长令牌）后写入 `experience_memories`；`MemoryService.retrieve` 使用 pgvector 余弦距离 + 技术栈标签过滤，Top-5、阈值 ≥0.78，仅返回当前工作空间或全局经验，并注入 Strategist 提示词（usage_count 自增）。
- **SAST 引擎** `app/sast/`：基于 Tree-sitter（Python/Go/Java/TypeScript）提取路由、鉴权拓扑与 SQL 注入/命令执行/SSRF/反序列化 Sink，输出 `SASTRoute` / `SASTHypothesis`；循环导入资产标记 `source=SAST_EXTRACTED`；注入 `SAST_HYPOTHESIS` 检查点；忽略 `.git/node_modules/vendor/dist/build/__pycache__`，单文件 ≤1MB，整库超时 120s。
- **PlaybookCompiler** `app/playbook/compiler.py`：`CONFIRMED` 漏洞读取关联 `EvidenceCapsule` 生成 `NemesisX YAML`（敏感 Header 转 `{{vault.*}}` 引用），持久化并触发一次 0-Token 自检（`STILL_VULNERABLE` 才 `is_verified=true`），写入 `RetestRun(token_cost=0)`。
- **工具目录与 MCP** `app/engine/tools.py`、`mcp_client.py`：声明式 `ToolRegistry`（权限 `READ_ONLY` / `ACTIVE_VERIFY`，`READ_ONLY` 自动隐藏写工具）；MCP Streamable HTTP JSON-RPC 客户端（initialize / tools/list / tools/call，支持 JSON 与 SSE 响应），`readOnlyHint` 工具映射只读权限并注册为 `mcp.<server>.<tool>`。

## Milestone 4：实时事件流、全量业务闭环与安全 IDE 工作台

### 事件总线与 gRPC Hub 共享
- `app/events/`：`EventBus` 抽象 + `InMemoryEventBus`（进程内缓冲与回放）+ `NatsEventBus`（JetStream 流 `NEMESISX_EVENTS`，主题 `nemesisx.events.<engagement_id>`，事件 id 即流序号，`Last-Event-ID` 通过 `BY_START_SEQUENCE` 精确续传）；`EVENT_BUS=auto|nats|memory`，NATS 不可达时自动回退内存总线不阻塞启动。
- 事件类型（6 类）：`checkpoint.created`、`traffic.telemetry`、`tool.output.chunk`、`finding.discovered`、`gateway.alert`、`engagement.status`。Go Runner 回传的遥测/告警/工具输出在 `RunnerControlServicer` 中入总线；编排器在检查点、发现与终态转移时发布事件。
- `lifespan` 可选内嵌 `RunnerControlService` gRPC 双监听（`GRPC_EMBED_ENABLED=true`，enrollment `GRPC_PORT` / mTLS `GRPC_MTLS_PORT` 或 `+1`），与 FastAPI 进程内引擎共享同一个 `RunnerSessionHub` 与事件总线；关闭时优雅停机。

### 新增 API（`/api/v1`）
| 方法与路径 | 说明 |
| --- | --- |
| `GET /engagements/{eid}/events` | SSE 实时流（Bearer 鉴权，`Last-Event-ID` 头或 `?last_event_id=` 续传，`?max_events=` 有界回放，保活注释 `: keepalive`） |
| `POST /engagements/{eid}/replay` | 经 Runner SafetyGateway 手工重放 HTTP 请求（503/504/400 RFC 9457 映射，审计不落敏感 Header 值） |
| `PATCH /engagements/{eid}` | 改名/描述/切换 `READ_ONLY`↔`ACTIVE_VERIFY`（切换需 `engagement:switch_active_mode`） |
| `GET /engagements/{eid}/side-questions` | 旁路提问历史 |
| `POST /findings/{fid}/retests` · `GET .../retests` | 复测：优先 0-Token 确定性 Playbook；`auto` 在无剧本或 INCONCLUSIVE/ERROR 时回退 AI 自适应验证（重放证据胶囊请求 + Verifier 判定，记录真实 token 消耗）；驱动 finding 状态（FIXED / REOPENED） |
| `GET /workspaces/{wid}/findings` | 漏洞列表（`status` / `severity` / `engagement_id` 过滤） |
| `GET /workspaces/{wid}/playbooks`、`GET/PUT /playbooks/{pid}` | 剧本库列表/详情/编辑（保存 +1 版本并重置验证状态） |
| `GET /workspaces/{wid}/runners`、`POST /workspaces/{wid}/runner-tokens` | Runner 舰队在线状态 + 一次性 Bootstrap Token（仅存 SHA-256） |
| `GET/POST/PATCH/DELETE /workspaces/{wid}/llm-endpoints`、`/llm-endpoints/{id}` | LLM 路由池配置管理（owner） |
| `GET/POST/PATCH/DELETE /workspaces/{wid}/notification-channels`、`POST /notification-channels/{id}/test` | 通知渠道管理与测试投递（SSRF 校验在保存时即执行，列表隐藏密钥字段） |
| `POST /engagements/{eid}/archive`、`POST /workspaces/{wid}/archives/restore` | 脱敏 `.nmx` ZIP 归档导出（`manifest.json` + `data/*.json` + `blobs/<sha256>`，全量 SHA-256 清单）与跨工作空间恢复（重新映射 UUID、指纹/资产去重、校验篡改/路径穿越） |
| `GET /workspaces/{wid}/overview` | 仪表盘聚合指标 |

### 通知、脱敏与归档
- `app/notify/`：`ssrf.py`（强制 http/https、拒绝内网/回环/链路本地/元数据/URL 凭证，DNS 解析全部 IP 校验，连接固定解析 IP 并携带 `Host` + TLS `sni_hostname` 防 DNS Rebinding）、`redaction.py`（Bearer/Basic、常见 Key 形态、query 参数、字面量密钥脱敏）、`providers.py`（`FEISHU`/`DINGTALK`/`WECOM`/`SLACK`/`EMAIL`/`WEBHOOK` 六通道，飞书/钉钉签名，`dispatch_workspace_event` 按启用的 `notification_rules` 的事件类型与最低严重度路由，Vault 密钥解密后仅用于发送与脱敏）。
- `app/archive/`：`sanitize.py` 递归脱敏敏感键与文本；`builder.py` 生成确定性 ZIP（固定时间戳、条目排序）与哈希清单；`restore.py` 校验条目路径白名单/数量/解压大小/哈希，重建战役图谱并去重。

### 前端安全 IDE 工作台（`web/`）
- **类型化客户端**：`services/control-plane/scripts/export_openapi.py` 导出 OpenAPI 3.1 至 `web/src/api/openapi.json`；`npm run gen:api` 生成 `web/src/api/schema.d.ts`（所有业务代码仅经 `@/api/types` 取 `components['schemas']`，零 `any`）。
- **应用壳**：`/login` 登录/注册；56px Activity Bar + 48px Topbar、工作空间切换、`Ctrl/⌘+K` 命令面板、主题切换、角色徽章、`<RequirePermission />` 权限矩阵镜像。
- **页面**：总览仪表盘、评估战役（新建/恢复 `.nmx`）、资产（`<AssetDslInput />` + 聚合指标）、漏洞中心（状态流转 + 0-Token/AI 复测 + 历史）、剧本库（`<PlaybookEditor />` Monaco YAML）、Runner 舰队（在线状态/指标/Bootstrap Token）、设置（工作区/成员/密钥库/LLM 端点/通知渠道/审计日志）。
- **核心工作台 `/engagements/:eid`**：Allotment 三栏分屏；顶栏状态与模式徽章（切换 `ACTIVE_VERIFY` 强制二次确认）、熔断横幅（`gateway.alert` + `STALLED`）、控制按钮与 `.nmx` 导出；XYFlow 攻击路径画布（PLAN/TOOL_CALL/FINDING_DISCOVERY/COMPACTION 四类自定义节点 + 分支着色 + 时间线切换 + Fork 弹窗）；右侧检视器（思考链 / Monaco HTTP 流量编辑与重放 / 源代码）；底部抽屉（`@tanstack/react-virtual` 实时流量虚拟表 / 沙箱终端流 / 旁路提问）；`useEventStream` 基于 `fetch` 流式 SSE（Bearer、增量解析、`Last-Event-ID` 续传、指数退避重连）。
- **红线**：`web/src` 零 `any`/`@ts-ignore`、单文件 ≤600 行、Markdown 均经 DOMPurify、图标仅 Lucide；`pnpm/npm test`（Vitest + jsdom）覆盖权限矩阵、认证与事件 Store、SSE 增量解析、Markdown 消毒、命令面板、`<RequirePermission />`、模式切换确认、攻击图、流量虚拟表、DSL 输入、漏洞详情复测、通知渠道等 66 条用例。

### 本地联调
```bash
# 终端 1：基础设施（NATS JetStream 已在 compose 中）
docker compose -f deploy/docker-compose.yml --env-file deploy/.env.example up -d
# 终端 2：控制面（启用内嵌 gRPC 与 NATS 事件总线，单进程共享 RunnerSessionHub）
cd services/control-plane
EVENT_BUS=auto GRPC_EMBED_ENABLED=true .venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# 终端 3：Web 工作台（Vite 代理 /api → 127.0.0.1:8000）
cd web && npm run dev
```

## 自检

```bash
bash scripts/selfcheck.sh
```

覆盖：`buf lint` → Go `gofmt`/`go vet`/`golangci-lint`/`go test`/`go build`(含 `nemesis-node` 可执行文件) + `/healthz` 冒烟 → 拉起 compose 全部基础设施（PostgreSQL 16 + pgvector、NATS JetStream、MinIO）→ `alembic upgrade head` + `alembic check` → 控制面 `ruff`/`mypy --strict`/`pytest`（真实 PostgreSQL、MinIO、NATS 及 Python↔Go 真实 gRPC 端到端测试）→ 导出 OpenAPI 3.1 并生成 `web/src/api/schema.d.ts` → Web `typecheck`/`vitest`/`build` → `docker compose config` → 单文件行数与 `any`/`@ts-ignore` 扫描（生成的 `schema.d.ts` 除外）。

## 里程碑进度

**Milestone 0（已完成并提交，`2b403ca`）**
- [x] `proto/`：`buf.yaml`、`buf.gen.yaml`、`runner/v1/runner.proto`，接通 Go/Python 双语言生成
- [x] `services/control-plane/`：`pyproject.toml`、FastAPI 骨架、`/healthz`、Alembic 配置
- [x] `services/execution-node/`：`go.mod`、`cmd/nemesis-node` CLI 骨架、`/healthz`
- [x] `web/`：Vite 6 + React 19 + Tailwind v4 + TanStack Router/Query + Zustand 骨架
- [x] `deploy/docker-compose.yml`：PostgreSQL 16 + pgvector、NATS JetStream、MinIO + 桶初始化

**Milestone 1（已完成并提交，`9bc65f2`）**
- [x] 22 张核心表的 SQLAlchemy 2.0 模型与迁移 `0001_m1_schema`（UUIDv7 主键、TIMESTAMPTZ、软删除、pgvector HNSW、GIN 索引）
- [x] Argon2id、JWT、AES-256-GCM `enc:v1:` Secret Vault、租户仓储隔离、声明式 RBAC 与不可篡改审计
- [x] 资产检索 DSL（AST、深度/条件限流、参数化 SQL 编译）与 `POST .../assets/query`
- [x] 认证、工作空间、成员、Secret Vault、资产与审计接口 + 响应信封 / RFC 9457 错误
- [x] 真实 PostgreSQL 16 + pgvector 的单元与集成测试

**Milestone 2（已完成并提交，`ed061b5`）**
- [x] 控制面 `RunnerControlService`：`EnrollRunner`（Bootstrap Token + CSR 签发）、`EstablishSession`（心跳入库与事件记录）、`UploadEvidence`（分片 + SHA-256 + S3/MinIO 落盘），enrollment/mTLS 双监听
- [x] Go 纯出站 mTLS 节点：注册、心跳、命令分发（`sync_policy` / `execute_tool` / `execute_playbook` / `replay_http` / `cancel_task`）
- [x] 物理级安全网关：MITM 动态证书、Scope（DNS Rebinding 防护）/ Operation Mode / Circuit Breaker / WAF Sentinel、遥测与证据回传
- [x] 隔离沙箱运行时接口与 Docker/Podman 驱动（gVisor 可配）
- [x] 0-Token Playbook YAML 引擎与三态判定
- [x] Go 单元测试（网关、熔断、WAF、Scope、Replay 三态、沙箱、命令分发）+ Python 真实 gRPC/端到端测试

**Milestone 3（已完成并提交，`7712ae9`）**
- [x] `ModelRouter` 多供应商适配、三档路由、健康窗口、抖动退避重试、故障降级与审计落库
- [x] 四角色 DAG 编排、CheckpointStateSnapshot、Fork 时间旅行与并行分支原子 UPSERT 去重
- [x] 三重刹车（STALLED / 预算 wrapup / 取消广播）、70% Compactor 与独立侧边提问
- [x] MemoryDistiller + pgvector 混合检索（标签过滤 + 余弦 ≥0.78 Top-5）
- [x] Tree-sitter 四语言 SAST（路由/鉴权/Sink 提取 + OOM 边界 + SAST_EXTRACTED 入库 + 假设注入 DAG）
- [x] PoC-to-Playbook 编译器（YAML + 0-Token 自检）与声明式工具目录 / MCP 客户端
- [x] 36 项新增单测/集成测试（Mock LLM 全链路、Fork 并行、死循环刹车、路由故障降级、pgvector、真实样本 SAST、编译自检）

**Milestone 4（已完成，待验收）**
- [x] `app/events/`：NATS JetStream 事件总线 + 内存回退；6 类事件由编排器/gRPC Servicer 统一发布；`lifespan` 可选内嵌 gRPC 与 `RunnerSessionHub` 共享
- [x] SSE `GET /engagements/{eid}/events`（`Last-Event-ID` 续传）、HTTP 重放、复测（0-Token 剧本 + AI 兜底）、`.nmx` 脱敏归档导出/恢复、通知渠道与 `app/notify/`（SSRF + 脱敏）
- [x] 支撑 API：漏洞/剧本/资产/审计读写、Runner 舰队与 Bootstrap Token、LLM 端点、通知渠道、工作空间总览
- [x] OpenAPI 3.1 导出与类型化客户端（`web/src/api/schema.d.ts` 由 `openapi-typescript` 生成）
- [x] 前端：登录、Activity Bar/Topbar/工作空间切换/`Ctrl+K` 命令面板、`<RequirePermission />`、总览/战役/资产/漏洞/剧本/Runner/设置页面与安全 IDE 工作台（Allotment + XYFlow + Monaco + 虚拟流量表 + SSE）
- [x] 测试：事件总线/SSE/NATS/gRPC 嵌入式、重放、复测、剧本、Runner、LLM 端点、总览、通知（库 + API）、归档（库 + API），以及 66 条前端 Vitest 用例
