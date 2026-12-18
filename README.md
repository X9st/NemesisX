# NemesisX

面向企业级安全团队的人机协同自动化渗透测试与漏洞生命周期管理平台 —— **控制面（Python / FastAPI）+ 执行面（Go）+ 安全 IDE 工作台（React）** 三层事件驱动架构，跨服务契约由 Protobuf（Buf）与 OpenAPI 3.1 强制约束。

> 全部设计与开发规范见 [`CLAUDE.md`](./CLAUDE.md) 与 [`docs/`](./docs)。当前进度：**Milestone 0 已完成（已提交），Milestone 1 数据底座、多租户 RBAC 与资产 DSL 已实现（待验收）**；后续里程碑按 `docs/` 规范推进。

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
│   └── src/                        # api / components / features / routes / stores / styles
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

## 自检

```bash
bash scripts/selfcheck.sh
```

覆盖：`buf lint` → Go `gofmt`/`go vet`/`golangci-lint`/`go test`/`go build` + `/healthz` 冒烟 → 拉起 compose PostgreSQL 并 `alembic upgrade head` + `alembic check` → 控制面 `ruff`/`mypy --strict`/`pytest`（真实测试库）→ Web `typecheck`/`build` → `docker compose config` → 单文件行数与 `any`/`@ts-ignore` 扫描。

## 里程碑进度

**Milestone 0（已完成并提交，`2b403ca`）**
- [x] `proto/`：`buf.yaml`、`buf.gen.yaml`、`runner/v1/runner.proto`，接通 Go/Python 双语言生成
- [x] `services/control-plane/`：`pyproject.toml`、FastAPI 骨架、`/healthz`、Alembic 配置
- [x] `services/execution-node/`：`go.mod`、`cmd/nemesis-node` CLI 骨架、`/healthz`
- [x] `web/`：Vite 6 + React 19 + Tailwind v4 + TanStack Router/Query + Zustand 骨架
- [x] `deploy/docker-compose.yml`：PostgreSQL 16 + pgvector、NATS JetStream、MinIO + 桶初始化

**Milestone 1（已完成，待验收）**
- [x] 22 张核心表的 SQLAlchemy 2.0 模型与迁移 `0001_m1_schema`（UUIDv7 主键、TIMESTAMPTZ、软删除、pgvector HNSW、GIN 索引）
- [x] Argon2id、JWT、AES-256-GCM `enc:v1:` Secret Vault、租户仓储隔离、声明式 RBAC 与不可篡改审计
- [x] 资产检索 DSL（AST、深度/条件限流、参数化 SQL 编译）与 `POST .../assets/query`
- [x] 认证、工作空间、成员、Secret Vault、资产与审计接口 + 响应信封 / RFC 9457 错误
- [x] 真实 PostgreSQL 16 + pgvector 的单元与集成测试

不在以上里程碑内（按 `CLAUDE.md` 顺序推进）：Go 网关四重防线与沙箱、DAG 编排与 SAST、IDE 工作台完整交互、`.nmx` 归档与全栈 compose。
