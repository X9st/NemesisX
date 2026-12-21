# NemesisX — PROJECT_STATE

- 更新时间：2026-12-18
- 当前阶段：**Milestone 6（全局去 AI 模板化与交互体验升级）实现完成，待用户验收（M5+M6 改动尚未提交/推送）**
- 已提交基线：`2b403ca`（M0）、`9bc65f2`（M1）、`ed061b5`（M2）、`7712ae9`（M3）、`0b96323`（M4）
- 当前工作树：M5 改动未 commit（按用户要求等最终验收后统一 push）

## Milestone 5 已完成（产物路径）

| 模块 | 产物 |
| --- | --- |
| 通知自动广播 | `app/notify/bridge.py`（`NotificationBridge` + `build_notification`）、`app/events/{bus,nats_bus,types}.py`（新增 `finding.confirmed`、`subscribe_all`）、`app/api/findings.py` 与 `app/engine/orchestrator_tools.py` 发布 `finding.confirmed`、`app/main.py` lifespan 启动/停止桥接 |
| 归档恢复回写 | `app/archive/restore.py`（`evidence_store` 参数、blob 写入与 `s3_object_key` 重写）、`app/api/archive.py` 传入 `create_evidence_store(settings)` |
| Monaco 离线 | `web/src/components/MonacoEditor.tsx`（本地 `monaco-editor` + YAML/JSON + `?worker`）、`PlaybookEditor.tsx` / `TrafficReplayTab.tsx` 改用包装组件、移除 `@monaco-editor/react` |
| 容器化 | `services/control-plane/Dockerfile` + `scripts/docker-entrypoint.sh`、`services/execution-node/Dockerfile`、`web/Dockerfile` + `web/nginx.conf`、三个 `.dockerignore`、`.gitattributes`（LF 保护） |
| 编排 | `deploy/docker-compose.yml`（`--profile full`: control-plane/runner/web + 共享卷 + 健康依赖）、`deploy/.env.example`（M5 构建参数与端口） |
| 运行时配置 | `app/core/config.py`（`notification_auto_dispatch`、`runner_auto_bootstrap_token`、`grpc_tls_extra_sans`（`NoDecode`）、`grpc_advertise_host`）、`app/core/pki.py`（可配置 SAN + 证书自动重签）、`runner_token_service.ensure_auto_bootstrap_token`、`runner_grpc` 合并 token preset labels 与 `advertise_host` |
| 测试 | `tests/test_m5_closures.py`（10 项：subscribe_all、桥接映射/启停/异常、CONFIRMED 事件、自动 Token、嵌入式 lifespan、PKI SAN、逗号列表配置）、`tests/test_archive_api.py`（增加 blob 回写断言）、`tests/test_events_nats.py`（NATS subscribe_all） |
| 脚本/文档 | `scripts/fullstack_smoke.py`、`scripts/selfcheck.sh`（离线 Monaco 产物校验 + full profile 配置校验）、`README.md`（一键启动/默认地址/首次管理员/内网节点/冒烟） |

## 关键实现与坑

1. **pydantic-settings 逗号列表**：`list[str]` 字段从环境变量读取时 v2 会先 `json.loads`，逗号字符串会抛 `SettingsError`；用 `Annotated[list[str], NoDecode]` + `field_validator(mode="before")` 解决（`cors_origins` 与 `grpc_tls_extra_sans`）。
2. **容器内 gRPC 通告地址**：`GRPC_HOST=0.0.0.0` 时不能在 `EnrollRunnerResponse.control_plane_endpoint` 通告 `0.0.0.0`；新增 `GRPC_ADVERTISE_HOST`（compose 默认 `control-plane`）+ `GRPC_TLS_EXTRA_SANS` 将 `control-plane` 写入服务端证书 SAN；外部节点需设置宿主机 IP/DNS 到这两个变量。
3. **Runner 容器引导**：Go 节点首次注册需本地 CA 文件；compose 将 `control-plane-data` 只读挂载到 `/cp-ca` 并以 `--ca-cert /cp-ca/pki/control-plane-ca.crt` 启动；`RUNNER_AUTO_BOOTSTRAP_TOKEN` 在控制面 lifespan 中以哈希持久化并保持可复用（节点状态卷重建后可重新注册），`EnrollRunner` 将 token 的 preset labels 合并进节点标签。
4. **构建镜像**：Docker Hub 拉取受网络限制时用镜像源预拉并 `docker tag`；`# syntax=docker/dockerfile:1.7` 会触发 BuildKit 拉取外部 frontend 镜像导致卡住，已移除；PyPI 默认使用清华镜像（Docker 内 aliyun 镜像限速严重）；Go `.dockerignore` 不能排除 `gen/`（需要生成的 protobuf 代码）。
5. **全栈联调**：`docker compose ... --profile full up -d --build` 后 `python scripts/fullstack_smoke.py` 实测通过（Web `/healthz`、`/api/v1/meta` 代理、首个管理员注册、Runner 上线、战役创建与启动、经 Nginx 的 SSE 0.01s 无缓冲返回、SPA 回退）。

## 待办 / 验收后

1. 用户最终验收 M5：`bash scripts/selfcheck.sh` 全绿 + 全栈容器构建/冒烟通过；随后一起 `git push` 到 GitHub。
2. 生产前：替换默认 `JWT_SECRET_KEY` / `VAULT_MASTER_KEY` / `RUNNER_AUTO_BOOTSTRAP_TOKEN`（或置空改为 UI 一次性 Token）、`APP_ENV=production`；按需提供内网镜像源构建参数；外部共享 MinIO/NATS 时调整 compose 环境变量。
3. 可选后续：控制面多副本（无状态 API + 外置 NATS/DB/S3）、Helm Chart、通知自动广播的并发 worker 池与速率限制。


## Milestone 6（交互体验升级，未提交）

- 后端支撑：`app/core/config.py` JWT 默认有效期 1440 分钟（24h）；`app/api/runners.py` 新增 `DELETE /runners/{id}`（仅离线节点、审计 `runner.removed`、全局节点仅系统管理员）；`app/engine/llm_probe.py` + `app/api/llm_endpoints.py` + `schemas.py` 新增草稿/已保存端点探活接口（`POST /workspaces/{wid}/llm-endpoints/test`、`POST /llm-endpoints/{id}/test`，返回 ok/latency_ms/status_code/message，支持临时 API Key 或 Vault 凭证）；`app/main.py` 注册 runners 路由；`deploy/.env.example`、`deploy/docker-compose.yml` 增加 `ACCESS_TOKEN_EXPIRE_MINUTES=1440`；`tests/test_m6_support.py` 新增 5 项测试，更新 JWT 过期断言（3600→86400/25h）。
- 前端基础：`src/lib/sessionExpiry.ts` + `src/api/http.ts` 401 拦截 + `src/main.tsx` 处理器 + `router.tsx` `/login` 支持 `redirect/expired` 查询参数；`PageHeader` 移除 eyebrow；`index.html` 标题；`ShortId` 点击复制组件；全站编辑点改为 8 位缩略并复制；UUID 全量展示排查完毕。
- 前端组件：`SlideDrawer`、`SectionToolbar`、`KeyValueEditor`、`ShortId`；`CreateEngagementDialog`（任务名称→测试目标必填→运行模式卡片→描述→高级配置 details + 标签键值/在线节点标签建议）、`CreateAssetDialog`、`RunnersPage`（抽屉生成密钥、离线节点行内确认移除、在线/总数展示与总览口子统一为 `runner.online`）、设置五 Tab（Workspace 编辑/新建抽屉+数字配额；Members/Secrets/LLM/Channels 工具栏「新建/添加」按钮+抽屉）；凭证按类型动态表单；LLM 端点抽屉支持直接输入 API Key 自动创建凭证、Vault 凭证下拉、草稿/已保存端点「测试连接」；ForkModal、RestoreArchiveDialog 也迁移到 SlideDrawer；Modal 仅保留模式切换确认。
- 页面细节：AssetsPage 自动加载全部（`risk >= 0`）、AssetDslInput 默认折叠单行搜索 + 高级筛选展开字段/运算符芯片（字段与运算符修正为后端实际语法：type/host/port/tag/tech/source/risk/has_finding、= != ~ > >= < <= IN AND OR NOT）；FindingsPage 筛选单行 gap-3/w-44；AttackGraph 空状态「立即启动任务」按钮（WorkbenchPage 调用 control 接口）；WorkbenchHeader 探索路径 nowrap + ShortId；TrafficTable flex 布局 URL `flex-1` + ShortId；SandboxTerminal task_id 8 位。
- 前端测试：17 文件 73 用例通过（更新 AssetDslInput、ChannelsSection 用例，新增 SlideDrawer、http 401 会话过期测试）；`npm run build` 通过；OpenAPI 已重新导出生成 `schema.d.ts`（42 paths / 119 schemas）。

## Milestone 7（外部扩展能力建设：Skill 技能库 + MCP 服务与自定义沙箱工具，待验收）

- 更新时间：2026-12-21
- 数据模型与迁移：`app/domain/models/extensions.py`（`Skill` / `McpServer` / `CustomTool`）、`Engagement` 新增 `skill_ids` / `mcp_server_ids` / `custom_tool_ids`（JSONB，创建时解析继承或显式绑定）；迁移 `migrations/versions/0002_m6_extensions.py`。
- 后端接口：`app/api/skills.py`（CRUD + `POST /skills/import`，`app/domain/services/skill_import.py` 解析 MD Frontmatter 与 ZIP SKILL.md/参考文件摘要，路径穿越/符号链接/解压大小/文件数校验）；`app/api/mcp_servers.py`（CRUD + `/sync`，`app/engine/mcp_service.py` 负责 SSRF 校验 + `MCP_ALLOWED_HOSTS` 白名单 + 凭证解密 + 工具缓存）；`app/api/custom_tools.py`（CRUD + `app/engine/custom_tools.py` argv 模板校验/渲染）。全部写操作使用 `extension:manage` 权限（SECURITY_AUDITOR 只读）并写审计日志。
- MCP 客户端：`app/engine/mcp_client.py` 支持 Streamable HTTP 与 legacy SSE 双传输；`register_cached_mcp_tools` 将缓存工具注册为 `mcp.<server>.<tool>`，`readOnlyHint` 决定 READ_ONLY 可见性。
- 编排器：`app/engine/orchestrator_extensions.py` 按任务绑定加载技能、MCP 与自定义工具；`roles.py` / `templates/{strategist,operator}.v1.md` 注入 `{{skills}}`；根检查点与 TOOL_CALL 检查点记录 `skills` / `mcp_servers` / `custom_tools` 元数据；自定义工具经 `_execute_custom_tool` 渲染 argv 后走 `runner.execute_tool` 沙箱，READ_ONLY 下自动屏蔽 `requires_active_mode=true`。
- 前端：`/skills`（`features/skills/*`：导入抽屉支持拖拽 md/zip，编辑抽屉离线 Monaco Markdown）、`/tools`（`features/tools/*`：MCP 服务/自定义工具双 Tab，卡片同步/测活/工具展开、Token 自动入凭证库）、`CreateEngagementDialog` 高级配置新增「挂载技能」「挂载 MCP / 工具」多选默认勾选启用项；AppShell/CommandPalette/路由新增入口；`extension:manage` 前端权限镜像。
- 测试：后端 `tests/test_m6_skills.py`、`tests/test_m6_mcp_tools.py`、`tests/test_m6_custom_tools.py`；前端 `features/skills/__tests__/SkillsPage.test.tsx`、`features/tools/__tests__/ToolsPage.test.tsx`、`features/engagements/__tests__/CreateEngagementBindings.test.tsx`。
- 部署配置：`deploy/.env.example` / `deploy/docker-compose.yml` 新增 `MCP_ALLOWED_HOSTS`；控制面依赖新增 `python-multipart`。
- 追加（2026-12-21）：`GET /api/v1/workspaces/{wid}/builtin-tools` 从工具注册表动态汇总内置工具（中文名/说明/分类/绑定角色/模式/参数 Schema/检查点 TOOL_CALL 调用次数）；`PATCH/DELETE /builtin-tools/{name}` 支持工作空间所有者配置非核心工具启停与调用提示词、恢复默认并写审计（`builtin_tool_overrides` 表，迁移 `0003_builtin_tool_overrides`），编排器加载扩展时应用覆盖配置；`/tools` 默认展示「系统内置工具」三列卡片网格，支持搜索/模式筛选与 `SlideDrawer` 结构化参数详情。
- 追加（2026-12-21）：内置 4 套系统预置技能（`app/domain/services/builtin_skills.py`：`web-recon-baseline` / `api-authz-audit` / `vuln-verify-workflow` / `sast-triage-guide`，`source_type='builtin'`，工作空间创建时自动初始化并在技能/任务接口幂等补齐；内置技能仅允许启停、不可编辑/删除，可复制为自定义技能）。`GET /skills` 与详情响应新增 `call_count` / `last_used_at`（按检查点 `payload->'skills'` 去重统计任务加载次数与最近时间）；前端 `/skills` 新增 4 项 KPI 概览卡片、内置徽标、调用次数/最近使用时间，以及内置技能「查看详情」「复制为自定义」「启停开关」操作。
