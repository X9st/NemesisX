# NemesisX — PROJECT_STATE

- 更新时间：2026-12-18
- 当前阶段：**Milestone 4（实时事件流、全量业务闭环与安全 IDE 前端工作台）实现完成，待用户验收**
- 已提交基线：`2b403ca`（M0）、`9bc65f2`（M1）、`ed061b5`（M2）、`7712ae9`（M3）
- 下一步（验收后）：本地提交 M4（建议 `feat: implement realtime events, business closure and security IDE workbench (Milestone 4)`，暂不 push），随后进入收尾/部署阶段

## Milestone 4 已完成（产物路径）

| 模块 | 产物 |
| --- | --- |
| 事件总线 | `app/events/{types,bus,nats_bus,__init__}.py`（InMemory / NATS JetStream，事件 id = 流序号）；`app/api/events.py`（SSE + `Last-Event-ID` + `max_events`） |
| 事件接线 | `app/engine/orchestrator*.py`（checkpoint/finding/status）、`app/infra/runner_grpc.py`（telemetry/alert/tool output + 可选 events 参数）、`app/infra/runner_hub.py`（task→engagement 绑定）、`app/main.py` lifespan（事件总线 + 可选内嵌 gRPC 共享 Hub） |
| 业务闭环 | `app/api/replay.py`、`app/engine/retest.py` + `app/api/retests.py`（0-Token + AI 兜底）、`app/api/playbooks.py`、`app/api/runners.py`、`app/api/llm_endpoints.py`、`app/api/overview.py`、`app/api/findings.py`（workspace 列表） |
| 通知 | `app/notify/{redaction,ssrf,providers,__init__}.py`、`app/api/notifications.py` |
| 归档 | `app/archive/{sanitize,builder,restore,__init__}.py`、`app/api/archive.py` |
| Schema / 文档 | `app/domain/schemas.py`（通用 `Envelope[T]`、`ProblemDetails`、M4 DTO）、`scripts/export_openapi.py`、`web/src/api/openapi.json`、`web/src/api/schema.d.ts` |
| 前端 | `web/src/api/*`、`lib/*`、`stores/*`、`components/*`、`features/{auth,dashboard,engagements,workbench,assets,findings,playbooks,runners,settings}/*`、`routes/router.tsx`、`vitest.config.ts`、`src/test/*` 与 14 个测试文件（66 例） |
| 测试（后端） | `tests/test_events.py`、`tests/test_events_nats.py`、`tests/test_replay_retests.py`、`tests/test_playbooks_runners_settings.py`、`tests/test_notify.py` + `test_notify_api.py`、`tests/test_archive.py` + `test_archive_api.py` |
| 环境 | `app/core/config.py`（EVENT_BUS / EVENT_STREAM_NAME / EVENT_SUBJECT_PREFIX / GRPC_EMBED_ENABLED / GRPC_HOST / GRPC_PORT / GRPC_MTLS_PORT / SSE_KEEPALIVE_SECONDS / NOTIFICATION_TIMEOUT_SECONDS / ARCHIVE_MAX_BYTES）、`pyproject.toml`（新增 `nats-py`、`httpx`）、`deploy/.env.example`、`scripts/selfcheck.sh` |

## 关键设计决策（M4）

1. **事件总线**：默认 `EVENT_BUS=auto`（优先 NATS JetStream，不可达 4s 内回退内存总线，保证单机无 NATS 也可启动）；测试设置 `EVENT_BUS=memory`。
2. **gRPC 嵌入**：`GRPC_EMBED_ENABLED=true` 时在 FastAPI lifespan 启动 enrollment + mTLS 双监听并共享 `engine.hub` 与事件总线；独立 `app/grpc_main.py` 仍保留。
3. **SSE**：`fetch` 流（前端带 Bearer），服务端以 `id: <JetStream/内存流序号>` 发送，断线用 `Last-Event-ID` 头与 `?last_event_id=` 双通道续传；`?max_events=` 供测试/有界回放。
4. **复测**：`auto` 先跑确定性 Playbook（0 token），仅在无剧本或 `INCONCLUSIVE`/`ERROR` 时回退 AI（重放证据胶囊原始请求 + Verifier 判定），两次尝试各自落 `retest_runs`，真实累计 token。
5. **通知安全**：保存渠道时即做 SSRF 校验（回环/私网/元数据/URL 凭证拒绝）；发送时连接固定解析 IP + `Host` + `sni_hostname`；列表/响应/审计均脱敏，Vault 密钥仅用于发送与脱敏。
6. **归档安全**：全量 JSON 先经 `sanitize_obj`（敏感键 + 文本模式）；ZIP 固定时间戳可复现；manifest 列明每个文件 SHA-256；恢复重新映射 UUID 并按 fingerprint/资产唯一键去重。
7. **OpenAPI 类型化**：响应通过 `responses={200: {"model": Envelope[...]}}` 声明而不改变序列化（保留既有测试契约），`openapi-typescript --default-non-nullable=false` 生成可选默认字段。

## 已知事项 / 后续可选

1. 前端 Monaco 默认走 CDN 加载器（离线环境需改为本地 `loader.config` + worker 配置）；`npm run build` 产物中 index chunk ~165KB gzip，可继续做 manualChunks 拆包。
2. 通知分发目前由 `NotificationDispatcher.dispatch_workspace_event` 提供并按规则过滤，已通过渠道测试接口与库测试验证；尚未在事件发布链路自动广播（可按需在事件总线加工作空间级订阅接线）。
3. `.nmx` 恢复只校验并统计 `blobs/<sha256>` 条目，不回写对象存储（避免跨环境覆盖证据桶）。
4. 审计导出/重放/复测/通知等新接口均写入 `audit_logs`，不含明文密钥或 Header 值。

## 下一步（≤3）

1. 用户验收 Milestone 4；确认后本地提交（不 push）。
2. `bash scripts/selfcheck.sh` 全量回归（含 66 条前端用例、NATS 集成测试、OpenAPI 生成校验）。
3. 视需要补充：通知事件自动订阅、MCP/LLM 端点健康检查 UI、compose 全栈（control-plane + node 容器化）。
