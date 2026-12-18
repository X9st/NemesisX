# NemesisX — PROJECT_STATE

- 更新时间：2026-12-18
- 当前阶段：**Milestone 3（多智能体 DAG 编排、LLM 路由池、经验记忆、SAST 与剧本编译器）实现完成，待用户验收**
- 已提交基线：`2b403ca`（M0）、`9bc65f2`（M1）、`ed061b5`（M2）
- 下一阶段（待确认后）：Milestone 4（React 安全 IDE 工作台）

## Milestone 3 已完成（产物路径）

| 模块 | 产物 |
| --- | --- |
| LLM 路由池 | `app/engine/llm_router.py`、`llm_providers.py`、`llm_types.py` |
| 智能体与编排 | `app/engine/prompt_templates.py`、`templates/<role>.v1.md`、`roles.py`、`state.py`、`orchestrator.py`、`orchestrator_tools.py`、`orchestrator_lifecycle.py`、`fork_service.py`、`runner_bridge.py`、`runtime.py` |
| 经验记忆 RAG | `app/engine/memory.py`（MemoryDistiller + HashEmbedder + MemoryService pgvector 检索） |
| SAST | `app/sast/{models,base,extractors,extractors_pygo,extractors_javaweb,engine}.py` |
| 剧本编译 | `app/playbook/compiler.py` |
| 工具目录 / MCP | `app/engine/tools.py`、`mcp_client.py` |
| 服务与 API | `app/domain/services/finding_service.py`（原子 UPSERT + 状态机）、`app/api/engagements.py`、`app/api/findings.py`、`app/api/deps.py`（Engagement 级 RBAC、EngineRuntime 依赖）、`app/main.py` 注入 `app.state.engine` |
| 测试 | `tests/test_llm_router.py`、`test_tools_mcp.py`、`test_memory_rag.py`、`test_sast.py`、`test_playbook_compiler.py`、`test_orchestrator.py`、`test_engine_api.py`、`engine_fakes.py`（共 36 项新增用例） |

## 待决策

1. 用户验收 Milestone 3 后提交（建议 `feat: implement multi-agent DAG, LLM router, memory RAG, SAST and playbook compiler (Milestone 3)`）；当前按要求未 commit。
2. 经验检索的 Embedding 生产实现：当前默认 `HashEmbedder`（离线确定性）；后续可接入真实 embedding 模型并保留相同接口——推荐 M4 前确定。
3. gRPC 控制面服务与 FastAPI 进程的 RunnerHub 共享方式（独立进程目前不共享内存 hub，单进程/测试注入可工作）；推荐在 M4/M5 通过共享总线（NATS）或同进程嵌入 gRPC Server 统一。

## 下一步（≤3）

1. 用户验收 Milestone 3 并确认提交；
2. Milestone 4：由 OpenAPI 生成前端强类型客户端、工作台壳层、XYFlow 攻击路径画布、Monaco 检视器、SSE 实时流；
3. 补充 worker bootstrap token / runner / LLM endpoints 的 REST 管理接口（供工作台设置页使用）。
