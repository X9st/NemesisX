# NemesisX — PROJECT_STATE

- 更新时间：2026-12-18
- 当前阶段：**Milestone 1（数据底座、多租户 RBAC 与资产 DSL）实现完成，待用户验收**
- 已提交基线：`2b403ca feat: initialize NemesisX monorepo scaffold and contracts (Milestone 0)`
- 下一阶段（待确认后）：Milestone 2（Go 分布式执行面与物理级安全网关）

## Milestone 1 已完成（产物路径）

| 模块 | 产物 |
| --- | --- |
| 数据模型 | `services/control-plane/app/domain/models/`（identity / asset / engagement / finding / memory / infra / audit）共 22 张表：UUIDv7 主键、TIMESTAMPTZ、软删除、GIN/HNSW 索引、`assets.source` 含 `SAST_EXTRACTED` |
| 迁移 | `services/control-plane/migrations/versions/0001_initial_schema.py`（`CREATE EXTENSION vector`、HNSW `vector_cosine_ops`、`trg_audit_logs_immutable` 触发器）；`alembic upgrade head` / `alembic check` 通过 |
| 安全原语 | `app/core/security.py`（Argon2id + HS256 JWT）、`app/core/crypto.py`（AES-256-GCM `enc:v1:`）、`app/core/rbac.py`（角色权限矩阵）、`app/core/ids.py`（UUIDv7）、`app/core/errors.py`（RFC 9457）、`app/core/envelope.py` |
| 租户隔离 | `app/infra/repositories/base.py`（`TenantRepository` 强制 `workspace_id` + 软删除过滤）、`app/api/deps.py`（`require_permission`，非成员 404） |
| DSL | `app/domain/dsl/`（lexer / parser / ast / compiler / errors）：AST 参数化编译，最大深度 6、条件 20、IN 值 50 |
| 服务与接口 | `app/domain/services/*`、`app/api/{auth,workspaces,members,secrets,assets,audit_logs}.py`：注册/登录/me、工作空间 CRUD、成员 RBAC、Secret Vault（加密存取/reveal/删除）、资产创建与 DSL 查询、审计日志只读 |
| 测试 | `services/control-plane/tests/`：138 项通过（覆盖安全原语、RBAC 矩阵、租户越权、审计不可变、Vault 密文、DSL 合法/非法/超限/注入、资产查询聚合与分页） |
| 自检 | `scripts/selfcheck.sh`（9 步：Proto → Go → PostgreSQL 拉起 → Alembic → ruff/mypy/pytest → Web → compose → 源码卫生） |
| 文档 | `README.md`（API 一览、安全要点、M1 进度）、`.env.example`（JWT / VAULT 变量） |

## 待决策

1. 用户验收 Milestone 1 后提交本次改动（`feat: ... (Milestone 1)`）；当前按要求未 commit。
2. 生产密钥注入方式（JWT_SECRET_KEY / VAULT_MASTER_KEY）在部署阶段的托管方案，M5 前确定。

## 下一步（≤3）

1. 用户验收 Milestone 1 并确认提交；
2. 启动 Milestone 2：Go `nemesis-node` mTLS 注册/会话/证据上传、`internal/gateway/` 四重防线（Scope / ReadOnly / CircuitBreaker / WAF）、`internal/sandbox/`、`internal/replay/`；
3. 同步补齐 `docs/02` 的 `engagement:switch_active_mode` 等预留权限对应接口（M2/M3）。
