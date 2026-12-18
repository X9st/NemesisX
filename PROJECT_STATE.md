# NemesisX — PROJECT_STATE

- 更新时间：2026-12-18
- 当前阶段：**Milestone 2（Go 分布式执行节点、物理级安全网关、0-Token 剧本引擎）实现完成，待用户验收**
- 已提交基线：
  - `2b403ca` Milestone 0 脚手架与契约
  - `9bc65f2` Milestone 1 数据底座、多租户 RBAC 与资产 DSL
- 下一阶段（待确认后）：Milestone 3（多智能体 DAG 编排、LLM 路由池、经验记忆与 SAST）

## Milestone 2 已完成（产物路径）

| 模块 | 产物 |
| --- | --- |
| 控制面 PKI / gRPC | `app/core/pki.py`、`app/infra/runner_grpc.py`（EnrollRunner / EstablishSession / UploadEvidence，enrollment 7443 + mTLS 7444）、`app/infra/runner_hub.py`、`app/infra/evidence_store.py`（Local + MinIO S3）、`app/domain/services/runner_token_service.py`、`app/grpc_main.py` |
| Go 执行节点 | `cmd/nemesis-node/main.go`、`internal/runner/{enroll,session,agent,handler}.go`（纯出站 mTLS、心跳、命令分发、UploadEvidence 分片） |
| 安全网关 | `internal/gateway/{ca,policy,scope,guard,breaker,waf,evidence,gateway,batch,types}.go`（MITM 动态证书、四重拦截、遥测批处理、证据胶囊） |
| 沙箱 | `internal/sandbox/{provider,docker}.go`（SandboxProvider 接口 + Docker/Podman CLI 驱动，gVisor 可配） |
| 0-Token 剧本 | `internal/replay/{playbook,jsonpath,template,executor}.go`（YAML DSL、变量/JSONPath/断言、三态判定） |
| Go 测试 | `internal/gateway/*_test.go`、`internal/replay/*_test.go`、`internal/sandbox/sandbox_test.go`、`internal/runner/handler_test.go` |
| Python 测试 | `tests/test_runner_grpc.py`、`tests/test_runner_e2e.py`（真实 Go 节点）、`tests/test_evidence_store.py`（真实 MinIO）、`tests/grpc_helpers.py` |
| 自检/文档 | `scripts/selfcheck.sh`（全量 compose + `.exe` 构建 + e2e）、`README.md`、`.env.example` |

## 待决策

1. 用户验收 Milestone 2 后提交（建议 `feat: implement Go execution node, safety gateway and 0-token replay (Milestone 2)`）；当前按约定未 commit。
2. 沙箱网络隔离强化：当前容器以 bridge + `host.docker.internal:host-gateway` 访问宿主机网关并注入代理环境变量（受限于单机 Docker 网络模型）；是否在后续里程碑引入独立 bridge + iptables 仅放行网关端口，或在生产环境启用 gVisor/专用网络命名空间——推荐在 Milestone 5 交付前完成。

## 下一步（≤3）

1. 用户验收 Milestone 2 并确认提交；
2. 启动 Milestone 3：`ModelRouter`、四角色 DAG `Orchestrator`（检查点分叉/防死循环刹车）、`MemoryDistiller` + pgvector RAG、Tree-sitter SAST、`PlaybookCompiler`；
3. 为 runner bootstrap token 与节点列表/执行命令补充 REST 管理接口（供 M4 工作台调用）。
