# NemesisX — PROJECT_STATE

- 更新时间：2026-12-18
- 当前阶段：**Milestone 0（脚手架、契约、本地基础设施）已完成**
- 下一阶段：Milestone 1（数据模型、认证、多租户 RBAC、资产 DSL）

## 本阶段目标

按 `CLAUDE.md` Milestone 0 初始化 Monorepo 三端骨架、Protobuf 契约与 `deploy/docker-compose.yml`，并保证三端可编译/启动且 `/healthz` 返回 200。

## 已完成（产物路径）

| 模块 | 产物 |
| --- | --- |
| 契约 | `proto/buf.yaml`、`proto/buf.gen.yaml`、`proto/runner/v1/runner.proto`（EnrollRunner / EstablishSession / UploadEvidence） |
| 契约生成 | `services/execution-node/gen/runner/v1/*.pb.go`、`services/control-plane/app/gen/runner/v1/*_pb2*.py` |
| 控制面 | `services/control-plane/pyproject.toml`、`app/main.py`、`app/api/{health,meta}.py`、`app/core/config.py`、`app/infra/contract_stubs.py`、`alembic.ini`、`migrations/`、`tests/` |
| 执行节点 | `services/execution-node/go.mod`、`cmd/nemesis-node/main.go`、`internal/{buildinfo,config,health}`、`internal/runner/contract_test.go`、子系统包占位 |
| 前端 | `web/`（Vite 6 + React 19 + Tailwind v4 + TanStack Router/Query + Zustand；`/healthz` 内置插件 + `/api` 代理） |
| 基础设施 | `deploy/docker-compose.yml`、`deploy/.env.example`（PostgreSQL 16 + pgvector / NATS JetStream / MinIO + 桶初始化） |
| 工程 | `README.md`、`.gitignore`、`scripts/selfcheck.sh` |

## 待决策

1. **MinIO 镜像替代**：上游 `minio/minio`、`minio/mc` 已从 Docker Hub 移除，现采用 Chainguard 构建的 `cgr.dev/chainguard/minio` 与 `minio-client`（digest 锁定）。推荐 Milestone 0–4 沿用；Milestone 5 交付前评估是否切换 RustFS / AIStor。**需要用户确认是否接受该替代。**
2. 本地工具链基线：`buf 1.76.0`（npm `@bufbuild/buf`）、`golangci-lint 2.16.0`、Go 工具链 1.26（`go.mod` 指令保持 1.23.0）。是否列入 CI 由用户定。

## 下一步（≤3）

1. 用户确认 Milestone 0 验收；随后进入 M1：SQLAlchemy 2.0 异步模型 + Alembic 首版迁移（UUIDv7 主键，覆盖 `docs/02` 核心表）。
2. Argon2id 认证 / JWT / AES-256-GCM SecretVault / 不可篡改 `audit_logs`。
3. RBAC `require_permission` 依赖注入 + 工作空间成员 API + 资产 DSL AST 编译器及单测。
