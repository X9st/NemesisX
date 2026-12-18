# NemesisX

面向企业级安全团队的人机协同自动化渗透测试与漏洞生命周期管理平台 —— **控制面（Python / FastAPI）+ 执行面（Go）+ 安全 IDE 工作台（React）** 三层事件驱动架构，跨服务契约由 Protobuf（Buf）与 OpenAPI 3.1 强制约束。

> 全部设计与开发规范见 [`CLAUDE.md`](./CLAUDE.md) 与 [`docs/`](./docs)。当前仓库处于 **Milestone 0（脚手架、契约与本地基础设施）**，业务逻辑从 Milestone 1 起按 `docs/` 规范推进。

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
│   │   │   ├── api/                # /healthz、/api/v1/meta
│   │   │   ├── core/               # pydantic-settings 配置
│   │   │   ├── infra/              # 生成桩导入与契约常量
│   │   │   └── gen/                # buf generate 产物（禁止手改）
│   │   ├── migrations/             # Alembic 异步配置（模型在 M1 落地）
│   │   └── tests/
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
.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

验证：`curl http://127.0.0.1:8000/healthz` → `{"status":"ok","service":"nemesisx-control-plane","version":"0.1.0"}`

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

覆盖：`buf lint` → Go `gofmt`/`go vet`/`go test -race`/`go build` + `/healthz` 冒烟 → 控制面 `ruff`/`mypy --strict`/`pytest` → Web `typecheck`/`build` → `docker compose config` → 单文件行数与 `any`/`@ts-ignore` 扫描。

## Milestone 0 范围

- [x] `proto/`：`buf.yaml`、`buf.gen.yaml`、`runner/v1/runner.proto`，接通 Go/Python 双语言生成
- [x] `services/control-plane/`：`pyproject.toml`、FastAPI 骨架、`/healthz`、Alembic 配置
- [x] `services/execution-node/`：`go.mod`、`cmd/nemesis-node` CLI 骨架、`/healthz`
- [x] `web/`：Vite 6 + React 19 + Tailwind v4 + TanStack Router/Query + Zustand 骨架
- [x] `deploy/docker-compose.yml`：PostgreSQL 16 + pgvector、NATS JetStream、MinIO + 桶初始化

不在本里程碑内（按 `CLAUDE.md` 顺序推进）：数据表与迁移、RBAC、Go 网关四重防线、DAG 编排与 SAST、IDE 工作台完整交互、`.nmx` 归档与全栈 compose。
