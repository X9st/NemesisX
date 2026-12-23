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

## 工作台体验优化（失败重试 / 按需节点详情 / 新手友好化）

- 后端恢复链路：`POST /api/v1/engagements/{eid}/control` 的 `start`/`resume` 现在允许 `FAILED` / `PAUSED` / `CANCELLED` 从最新检查点继续（仅 `COMPLETED`/`ARCHIVED` 返回 409）；`POST /interventions` 也允许对 `FAILED`/`CANCELLED` 任务注入新指令并 fork 分支重试，历史检查点完整保留。
- 工作台顶部：主状态操作按钮按状态切换（`启动任务`/`暂停任务`/`继续执行`/`重试 / 继续`），移除标题下方冗长护栏说明改由模式标签 Tooltip 展示，战果胶囊移至次行并降低视觉权重；新增 `TerminalReasonCard` 以人话展示失败/终止原因。
- 节点详情改版：右侧详情默认收起，点击工具卡片/画布/大纲节点按需滑出，头部提供 `X` 关闭按钮；`ThoughtChainTab` 默认以键值卡片展示执行动作、目标地址、响应状态与耗时、结果摘要/失败原因，原始 `payload`/`state_snapshot` JSON 折叠在默认收起的「查看原始技术数据」中。
- 底部指挥框：`FAILED`/`CANCELLED` 状态可输入补充说明并触发「带新指令重试」。
- 测试：新增 `tests/test_engagement_resume.py`、`WorkbenchHeader.test.tsx` 状态按钮测试与 `WorkbenchPage.test.tsx` 细节抽屉/失败重试测试；selfcheck 全绿（328 backend / 162 frontend）。

## 工作台单行工具栏 + Token 预算默认不限制（继续执行）

- 顶部工具栏：`WorkbenchHeader` 合并为单行 `h-12` 工具栏（返回、截断名称+完整标题/ID Tooltip、状态徽标+结束原因 Tooltip、对话流/拓扑画布紧凑分段、多路径时显示路径下拉、极简战果 `资产 X · 漏洞 X · 流量 X · 108k Token`、8px 呼吸连接圆点、单个可点击安全护栏模式胶囊 `ModeBadge`、图标导出/终止、主操作按钮）；移除第二行与 `ShortId`/结束原因徽标。
- Token 预算：`OrchestratorConfig.max_tokens` 默认 0；`safety_policy.token_budget` / `max_tokens` 允许 0（不限制），`_effective_limits` 返回 `max_tokens=None` 跳过所有预算检查；`EngagementControlRequest` 新增可选 `token_budget`（≥0），`control` 接口 atomic 热更新预算后 `commit` 再启动引擎（修复快速任务终态被请求会话覆盖的竞态）；`PATCH` 在执行中仅允许修改预算键；`COMPLETED + TOKEN_BUDGET_EXCEEDED/EXHAUSTED` 允许 `resume`。
- 前端：`controlEngagement(id, action, { tokenBudget })`；工作台对预算耗尽的完成任务显示「解除限制并继续」并调用 `resume` + `token_budget: 0`，`TerminalReasonCard` 展示提前收尾提示；新建/编辑任务表单 Token 预算改为「Token 预算」留空或 0 表示不限制并提交 `token_budget`。
- Skill 注入优化：`orchestrator_extensions` 改为先注入全部技能索引（名称/标签/简短描述），仅按当前任务/查询关键词匹配 Top-2 注入完整正文（单技能时直接注入，上限 12k 字符），Strategist/Operator 每轮按各自查询生成。
- 测试：新增 `tests/test_token_budget.py`、扩充 `test_engagement_resume.py` 与前端 `WorkbenchHeader`/`WorkbenchPage`/`CreateEngagementBindings` 用例；selfcheck 全绿（333 backend / 170 frontend）；control-plane 与 web 已重建 healthy。

## Agent 自主探索与恢复逻辑修复（幽灵预算记忆 / 提示词升级 / COMPLETED 继续指挥）

- 事故定位：任务 `漏洞挖掘` 首次运行至 6 步时因旧默认 `max_tokens=100000` 收尾为 `TOKEN_BUDGET_EXCEEDED`；点击「解除限制并继续」后，工作记忆仍残留 `Wrap-up (TOKEN_BUDGET_EXCEEDED) ...`，Strategist 误判预算仍耗尽，仅再探测 2 次首页即主动 `finalize`（`terminal_reason=null`，同时把旧收尾原因写进最终结论）；此外用户写在 `safety_policy.note` 的详细挖掘规则此前从未注入模型提示词。
- 恢复记忆清理：`app/engine/state.py` 新增 `apply_resume_context`（清除 `Wrap-up (...)` 前缀、`TOKEN_BUDGET_EXCEEDED/EXHAUSTED` 片段与「预算耗尽」措辞，追加固定 `[系统通知] 任务已恢复执行，当前无 Token 预算限制，请忽略此前的停止/预算耗尽提示，继续深入测试未完成的攻击面。`）；在 `orchestrator_lifecycle._prepare_branch` 最新检查点续跑路径、`fork_service.create_fork_checkpoint` 与带父节点的人工干预检查点处生效。
- 规划/执行提示词升级：新增 `templates/strategist.v2.md`（深挖攻击面链路、禁止重复请求、拒绝首页级空结论、结束前 JS/API 自检）、`templates/operator.v2.md`（禁止重复 URL/Method/参数、反馈重复后转向新路径）；`ACTIVE_VERSIONS` strategist/operator 升至 v2；`orchestrator` 将 `safety_policy.note` 与人工指令合并注入 `{{instruction}}`（标签：任务目标与规则 / 最新人工指令）；技能提示词上限调至 16k 字符以完整容纳 src-hunt。
- 编排器硬约束：`replay_http` 命中 `attempted_action_hashes` 时不再下发 runner，直接返回 `该请求已执行过，请转向新的路径或 JS 文件分析` 并写入工作记忆/检查点； Strategist 在 `step_count<=8` 且上下文存在 apiURL/JS/API 等线索时首次 `finalize` 被拦截，写入 PLAN 检查点 `finalize_rejected=true` / `reason=SELF_CHECK_REQUIRED` 并追加 `[系统自检]` 提醒后重新规划（每次运行最多一次）。
- 继续指挥：`POST /interventions` 仅拒绝 `ARCHIVED`（`任务已归档，无法发送指挥指令`）；`COMPLETED` 发送指令会自动 fork 人工干预分支、清理记忆、将状态唤醒为 `RUNNING` 并继续执行；前端 `CommandInputBar` 仅在 `ARCHIVED` 禁用，`COMPLETED` 提示「唤醒并继续」，发送成功 Toast「指令已提交，任务已唤醒继续执行」。
- 测试：新增 `tests/test_autonomy_guard.py`（重复拦截、finalize 自检、note/规则注入），扩展 `test_intervention_command.py`（COMPLETED 唤醒与记忆清理）、`test_engagement_resume.py`（恢复清理预算耗尽记忆）、`test_orchestrator.py`（重复请求仅首包下发）；前端 `WorkbenchPage.test.tsx` 新增 COMPLETED 发指令唤醒与 ARCHIVED 禁用用例。selfcheck 全绿（338 backend / 171 frontend）；control-plane 与 web 已重建 healthy。

## 探索能力升级：放宽步数 / 响应线索提取 / 规划引擎自动派发探索分支

- 步数限制：`OrchestratorConfig.max_steps` 默认 12→100，`safety_policy.max_steps` 允许 0（不限制，schema 校验非负）；编排器改为按「本轮 run_steps」计步，恢复/唤醒/重试不再把历史 `snapshot.step_count` 计入上限；`Wrap-up` 文本与 payload 记录 `run_steps`（历史累计 `step_count` 保留）；`remaining_steps` 支持 unlimited。前端新建/编辑表单最大步数允许 0，提示「留空默认 100，填 0 表示不限制步数」。
- HTTP 观测增强：新增 `app/engine/http_evidence.py`（`extract_http_evidence` / `normalize_url` / `normalize_request_key`）；`_record_observation` 输出高价值线索（`<script src>`、`<link>/<a href>`、`<form>`、内联 `SITE_CONFIG/apiURL/socketURL`、响应头 Server/Location/Set-Cookie 等、脚本/接口路径）与最多 3000 字符有效正文摘要，工作记忆上限提升到 12,000 字符并保留最近 2 条观测块，结构化线索写入 `CheckpointStateSnapshot.discovered_clues`。
- 语义去重：`replay_http` 按归一化请求身份（方法 + 归一化 URL：`/`、`/index.html`、`/?_r=` 等价，忽略噪声参数 + 请求头/请求体）存入 `attempted_request_keys`，重复请求直接拦截并反馈「该请求已执行过，请转向新的路径或 JS 文件分析」。
- 规划引擎自动派发：新增 `ExplorationBranch` 模型与迁移 `0004_exploration_branches`（branch_name/title/objective/source/status/priority/root_checkpoint_id/summary）；Strategist v2 支持 `dispatch` 动作（中文标题分支列表），并在 finalize 时基于 `discovered_clues` 自动派生方向（前端 JS 路由与接口提取 / 后台接口与鉴权排查（路径）/ WebSocket 接口安全测试 / 登录与认证流程测试，至少 2 个线索时）；`Orchestrator.run_branch` 顺序消费 PENDING 队列，每个分支以独立根检查点（step_count=0、active_goals=[objective]）执行并产出阶段结论，全部完成后才置 COMPLETED；`create_fork_checkpoint` 等人工分支同步登记 `source=HUMAN` 中文标题。
- API/前端：新增 `GET /api/v1/engagements/{eid}/branches`（`app/api/engagement_branches.py`，返回标题/来源/状态/步数）；左侧「执行大纲」改为中文标题 + 来源标签（自动规划/人工指令/主路径）+ 状态图标（待探索/运行中/已完成/失败/暂停）+ 步数，`main`/`cmd-*`/`auto-*` 等底层 ID 收进 Tooltip；顶部路径筛选同步显示中文标题；工作台在检查点/状态变化时刷新分支列表。
- 测试：新增 `tests/test_http_evidence.py`、`tests/test_exploration_branches.py`、`tests/test_step_limits.py`，扩充 `test_autonomy_guard.py`（语义去重）与 `test_intervention_command.py`（人工分支元数据）；前端新增最大步数 0 提交、自动规划分支大纲展示等用例。selfcheck 全绿（346 backend / 174 frontend），alembic 升级到 `0004_exploration_branches` 且 check 通过；control-plane 与 web 已重建 healthy。

## 不限步数/预算 + 并发探索分支 + 工作台四角色视图

- 默认不限制：`OrchestratorConfig` 默认 `max_steps=0`、`max_tokens=0`、`max_concurrency=3`；`max_steps=0` 与 `token_budget=0` 均跳过上限中断；`safety_policy.max_concurrency` 校验 1~5；前端新建/编辑表单「最大步数」「Token 预算」统一提示「留空或填 0 表示不限制」，留空提交 0，并新增「最大并发分支数」（默认 3，1~5）。
- 并发调度：新增 `app/engine/orchestrator_queue.py`（`OrchestratorQueueMixin`），`run_branch` 主分支结束后用 `asyncio.Semaphore(max_concurrency)` 并发消费探索分支队列；`ExplorationBranch` 状态 RUNNING/PENDING 均视为未完成，`_finish_branch` 仅在无未完成分支时置 COMPLETED，`_drain_exploration_branches` 兜底完成竞态；各分支独立根检查点/工作记忆/检查点互不覆盖，锁竞争用 `FOR UPDATE SKIP LOCKED` 领取队列；并发分支共用同一 `RunnerGateway` 与 engagement_id（共享 SafetyGateway QPS/熔断策略），检查点事件通过事件总线实时推送（含 branch_name 进度）。
- 工作台四角色与规划视图：`roleStyles.ts` 定义规划/执行/验证/整理语义色（accent/ok/warn/中性）；`OutlineSidebar` 顶部新增「当前协作状态」四角色微标（运行中按最新节点高亮当前角色并呼吸，其余置灰），探索列表上方新增可点击互斥选中项「规划引擎 · 全局研判」（运行状态图标 + 决策次数角标）；新增 `PlannerStream.tsx` 展示规划引擎全局记录（威胁线索汇总：JS/API/后台路径/表单/WebSocket；派发决策理由、目标拆解、分支阶段结论与可点击「进入分支探索」快捷链接；阶段性总结与最终结论）；选中分支时中间区域仅展示该分支检查点；`ConversationStream` 与 `ToolCallCard` 保留无边框极简排版并增加角色语义微标（规划/执行/验证/整理；工具调用右侧标明执行引擎/验证引擎及 Tooltip）。
- 测试：更新 `test_step_limits.py`（默认 0 与 0 覆盖 config 限制、非法 max_concurrency 422）、`test_exploration_branches.py`（新增 5 分支并发、并发上限=2、状态/检查点隔离、共用 engagement_id 与 SSE 事件断言）；前端新增协作状态条、规划视图按钮/切换、线索汇总/派发决策/跳转分支、工具角色徽标、默认步数/并发表单校验测试。selfcheck 全绿（347 backend / 179 frontend）；control-plane 与 web 已重建 healthy。

## 工作台顶部精简 + 拓扑树状布局 + 任务详情抽屉

- 顶栏精简：移除 `WorkbenchHeader` 中「对话流 | 拓扑画布」右侧的路径选择下拉框及相关 props（branches/branchTitles/branchFilter/onBranchFilterChange），路径切换统一由左侧执行大纲承担；任务标题右侧新增 `Info` 图标按钮打开任务详情。
- 拓扑画布（`TopologyCanvas.tsx`，保留 `AttackGraph` 兼容导出）：`graph/buildGraph.ts` 拆出 `graph/describe.ts` 并重写为自顶向下树状布局——任务根节点（目标）→ 分支锚点（主路径 / 自动规划 / 人工指令，带中文标题与来源徽标）→ 各分支列内纵向链式节点；默认缩放 `DEFAULT_TOPOLOGY_ZOOM=0.9`（min 0.35 / max 1.8），取消全图 fitView 蚂蚁线，`onInit`/聚焦时 `setCenter` 定位根节点或 `focusBranch` 对应分支；连续 ≥3 次工具调用按分支折叠为 `toolGroup` 节点（可展开/收起查看内部工具节点）；节点按四角色语义色（规划 accent / 执行 ok / 验证 warn / 整理 neutral）区分并带 `data-role`，点击任意节点（含分支锚点/工具组）按 `checkpointId` 打开右侧详情抽屉。
- 任务详情抽屉：新增 `EngagementDetailsDrawer.tsx`（基于 `SlideDrawer`，新增 `headerActions` 插槽）；展示任务描述与完整换行指令备注（`safety_policy.note`）、测试目标与自动推导的授权范围域名/IP 列表、运行配置（安全模式/并发数/最大步数/Token 预算/扫描节点条件）、已挂载 Skill/MCP/自定义工具名称（按绑定 ID 过滤查询）；右上角「编辑配置」快捷按钮关闭详情并打开 `EditEngagementDrawer`，保存后刷新任务数据。
- 测试：更新 `WorkbenchHeader.test`（无路径下拉 + 详情按钮）、`AttackGraph.test`（树状坐标/边/角色/折叠分组/ToolGroupNode/BranchNode）、新增 `TopologyCanvas.test`、`EngagementDetailsDrawer.test`、`WorkbenchPlannerView.test`（从页面测试拆分）；selfcheck 全绿（347 backend / 188 frontend），web 容器已重建 healthy。

## 执行链路收敛：分支防增殖、子分支隔离、共享去重、沙箱修复与取消清理

- 分支护栏：仅 `main` 允许 `dispatch`；子分支输出 `dispatch` 被拦截并写入 `dispatch_rejected/CHILD_BRANCH_DISPATCH_FORBIDDEN` 与固定反馈；新增 `max_branches`（默认 8，1~12，`safety_policy.max_branches`，前端高级配置可调）与 `prepare_branch_specs` 主题桶+关键词相似度语义去重（WebSocket/JS/后台鉴权等桶各保留一条）；`parse_dispatch_specs` 放宽到最多 12 条。
- 子分支隔离：`build_child_snapshot` 不再复制父级 12k 工作记忆与全部线索，仅注入目标范围/本分支 objective/相关线索（≤3000 字符、线索按主题桶筛选）；子分支零工具调用前 `finalize` 被拒绝（`NO_TOOL_EXECUTION`，要求执行核心探测或提供 `blocked_reason`）；子分支 `dispatch` 循环 3 次后暂停该分支。
- 共享去重与成本：新增 `engagement_request_fingerprints` 表（迁移 0005）与 `request_dedupe.py`，通过 `INSERT ... ON CONFLICT DO NOTHING` 原子认领请求指纹（Method+归一化 URL+关键请求头+Body），跨分支重复请求直接拦截并附带来源分支/检查点/线索指针，同时保留 Cookie 等鉴权差分；策略模板重排为静态规则前缀+动态快照，便于 Prompt Cache；策略输出上限提升至 4096 以修复截断导致 `INVALID_AGENT_OUTPUT`。
- 工具修复：Go sandbox `docker.go` 修复 `container name not found in run args` 的 off-by-one；`parseToolArguments` 强制 `{"args":[...]}`（拒绝 `{"command":...}`）；control-plane 新增 `tool_args.py` 校验并返回结构化修正提示（拒绝 `bash -c`/换行/空字节，保留 URL `&`）；runner `runTool` 将 stdout/stderr（截断）写回 `result_json` 并透传模型；compose runner 安装 docker-cli、挂载 docker.sock、暴露 18090 映射网关代理并新增 `nemesisx/sandbox-tools:local` 沙箱镜像；gateway CA PEM 通过环境变量 base64 写入沙箱 `/tmp` tmpfs 并修正 `SSL_CERT_FILE`。
- WS 与反失控：`derive_branch_specs` 在无 WS 工具且无凭证时不拆 WebSocket 分支；策略/执行提示词加入「HTTP GET 不能替代 WS 握手、401/业务未授权且无凭证时记录未测并结束」与 execute_tool 参数规范；分支级 `failure_streak`/`repeat_streak` 达 3 自动暂停该分支（`BRANCH_PAUSED`）不影响其他分支；`POST /engagements/{eid}/branches/{name}/skip` 跳过待探索分支；取消任务原子清理所有 PENDING 分支，人工指令唤醒不再复活旧队列；大纲待探索分支新增悬停跳过图标。
- 测试：新增 `tests/test_branch_guardrails.py`、`tests/test_request_dedupe.py`、`tests/test_tool_args.py`，扩展 Go sandbox/runner 测试及前端大纲跳过/表单上限测试；selfcheck 全绿（361 backend / 189 frontend）。
- 真实冒烟（cggl.ywicc.edu.cn，60s 手动取消）：2 条探索分支（无增殖），6 次工具调用 0 失败 0 重复，成功拉取并解析 `assets/index.3ff01391.js`（提取 `/zcy-admin`、SITE_CONFIG apiURL、登录路由等），curl 沙箱经 SafetyGateway 代理返回正常 stdout；总 Token 81,178（20 次 LLM 调用），单次工具平均约 13.5k Token。

## 工作台极致减法（移除底部抽屉 / 沉浸式隐藏全局顶栏）

- 底部抽屉彻底移除：删除 `BottomDrawer.tsx`、`SandboxTerminal.tsx`、`SideQuestionsPanel.tsx`、`TrafficTable.tsx` 及 `TrafficTable.test.tsx`；`WorkbenchPage` 移除 `drawerTab/drawerCollapsed/terminal/clearTerminal` 状态与渲染，仅保留中间唯一主输入框 `CommandInputBar`；顶栏流量胶囊改为选中当前/最新检查点并打开右侧节点详情「HTTP 流量」Tab；单次工具调用结果在对话流展开或右侧抽屉查看。
- 沉浸式全屏工作台：`AppShell` 在 `/engagements/:eid` 路径隐藏外层全局 `<header>`（工作区切换、全局搜索框、主题切换、用户头像），保留折叠侧边栏、全局 `CommandPalette`（Cmd+K 仍可唤起）与 Toast；外层容器增加 `data-workbench-immersive="true"`；其他列表/管理页保持原样。
- 顶栏路径下拉框已删除（统一由左侧执行大纲切换规划引擎/分支）；拓扑画布树状分叉布局（根节点→分支锚点→分支列内节点、默认 0.9 缩放、≥3 连续工具调用折叠）与任务详情 `SlideDrawer`（`safety_policy.note`/授权范围/运行配置/挂载 Skill/MCP/工具/编辑配置入口）保持有效。
- 测试：重写 `WorkbenchPage.test.tsx` 默认交互用例（断言无底部抽屉/Tab、曝光右侧 HTTP 流量详情），新增 `AppShell.test.tsx`（工作台隐藏全局导航、普通页保持、命令面板常驻）；删除旧 `TrafficTable.test.tsx`。selfcheck 全绿（361 backend / 188 frontend），web 容器已重建 healthy。

## 工作台视觉精修（浅灰底悬浮卡片 / 极简大纲 / 对话流去胶囊）

- 移除顶部全宽提示横幅：删除 `TerminalReasonCard.tsx`（任务已终止/中断大红框）与 `BreakerBanner.tsx`，并移除 `WorkbenchPage` 中「当前实时事件来自探索路径」提示条及相关未用辅助函数；失败/预算状态仅通过顶栏状态胶囊与主操作按钮表达。
- 布局重构：工作台根节点切换为 `.workbench-light` 浅色作用域（`styles/index.css` 覆盖浅色令牌：白底/浅灰分隔/深灰强调，尽量降低高饱和色），主背景 `bg-[#F8F9FA]`、内容区 `p-3 gap-3`；左侧大纲与右侧主视图（对话流/规划视图/拓扑画布 + 输入框）、右侧节点详情改为独立 `bg-white rounded-xl border border-slate-200/80` 圆角悬浮卡片；关联抽屉（任务详情/编辑配置/新建分支/模式确认）通过 `SlideDrawer`/`Modal` 新增的 `surfaceClassName="workbench-light"` 同步浅色化。
- 执行大纲瘦身：删除「当前协作状态」「规划状态」区块和横向分割线；顶部仅保留标题 + 紧凑 Token 统计（`入 112k · 出 12.3k`）；内容仅用 12px 轻灰小标题分组（`规划引擎` / `探索路径` / `已发现漏洞`），分支项保留来源与步数极简两行信息，选中态统一 `bg-slate-100 rounded-lg`，漏洞保留克制的严重级别徽标。
- 对话流降噪：`ToolCallCard` 工具行移除分支 ID 胶囊与角色底色胶囊，角色/分支收进行悬停 Tooltip 与展开详情；单行结构为箭头 + 淡灰图标 + 无衬线工具名 + 截断摘要 + 右侧纯文字耗时/状态码 + 绿勾/红叉；操作图标改为悬停淡入（`opacity-0 group-hover:opacity-100`）；`ConversationStream` 思考行与总结卡片移除饱和角色胶囊，统一 `text-slate-800/500/400` 层级与 `bg-slate-50/80` 卡片底色，时间/统计改为无衬线 `tabular-nums`，等宽字体仅保留在展开的 URL/请求与代码片段。
- 顶栏与配色：主操作按钮（启动/继续/重试/解除限制并继续/发送指令）使用 `Button` 新增 `dark` 变体 `bg-slate-900 hover:bg-slate-800 text-white`；顶栏改为浅灰背景无底边框、白底分段式视图切换、低饱和模式标签与图标按钮；连接状态/漏洞红点仅保留小面积语义色。
- 验证：更新 `WorkbenchPage`/`OutlineSidebar`/`ConversationStream`/`WorkbenchHeader` 相关断言并新增浅灰布局、紧凑 Token 统计、无横幅与悬停提示用例；`bash scripts/selfcheck.sh` 全绿（361 backend / 189 frontend），web 容器已重建并 healthy（http://localhost:8080 返回 200）。

## 对比度提升 + 漏洞报告标准化（全中文五段式 + 报告视图/代码复制/流量回填）

- 文字对比度：`.light` 与 `.workbench-light` 主题令牌加深（`--ink #0f172a`、`--ink-muted #1e293b`、`--ink-subtle #475569`）；工作台内清除全部 `text-slate-400/300` 可读文字，标题/漏洞标题/工具名统一 `text-slate-900`，URL/命令摘要/正文 `text-slate-700~800`，时间/耗时/步数/Token/占位提示等次要信息最低 `text-slate-600`；未做调整的通用组件通过浅色令牌同步加深。
- 漏洞报告后端规范化：新增 `app/domain/services/finding_report.py`（五段式 `漏洞描述/前置条件/复现步骤/危害/修复与建议` 报告构建、简体中文标题兜底、结构校验、原始 HTTP 请求与 curl 生成、胶囊请求提取）；`Verifier` 升级 `verifier.v2.md`（强制简体中文标题/报告/五段式/完整 Burp 原始请求包或 curl/可运行脚本/响应判定依据，max_tokens 4096 并注入真实请求 method/headers/body）；`Strategist` 升级 `strategist.v3.md` 增加中文漏洞报告规范；`_apply_verification` 落库前标准化报告与真实请求，`upsert_finding` 入库强校验/修复，归档导出 `data/findings.json` 增加脱敏后的标准化 `report_md`。
- 漏洞 API 字段：`FindingOut` 新增 `report_md`（五段式标准报告，旧数据自动由证据请求补全）与 `evidence_request`（来自最新 HTTP_TRAFFIC 证据胶囊的真实触发请求 method/url/headers/body/status_code）；列表、更新、状态流转接口统一返回；OpenAPI/TS 类型同步再生成。
- 前端报告视图：`InspectorPanel` 增加「漏洞报告」Tab（点击大纲漏洞或对话流漏洞卡片默认打开）并保留次级「HTTP 流量」Tab；新增 `FindingReportTab` 与 `findingReport.ts`（优先 `report_md`、旧数据前端五段式兜底）；`SanitizedMarkdown` 支持 `copyableCode`（围栏代码块渲染 React 节点并带一键复制按钮）；`TrafficReplayTab` 支持 `evidenceRequest` 优先回填真实请求、无请求时展示说明而不再输出空 `url: ""`；`/findings` 详情页同步展示统一「漏洞报告」。
- 测试：新增后端 `tests/test_finding_report.py`（提示词版本/五段式结构/中文校验/失败修复/真实请求回填）并更新 `test_orchestrator`、`test_autonomy_guard` 提示词版本断言；前端新增 `FindingReport.test.tsx`（五段式渲染、代码块复制、旧数据兜底、重放请求回填）与 markdown 分段测试，更新工作台/对话流测试。`bash scripts/selfcheck.sh` 全绿（前端 38 文件 195 项），`control-plane` 与 `web` 重建后均 healthy。

## 漏洞中心全宽列表 + 独立详情页 + 全站表格字体规范

- 列表重构：`FindingsPage` 删除右侧详情/占位面板与左右分栏，漏洞表格占满 100% 内容宽度；新增独立详情页路由 `/findings/$findingId`（`FindingDetailPage`），点击任意漏洞行或行内「查看详情」跳转详情页，顶部提供「返回漏洞中心」与「查看关联任务」入口。
- 独立详情页：全宽主栏展示标准全中文五段式漏洞报告（`FindingReportTab`/`SanitizedMarkdown` 代码块一键复制 Burp 请求包/curl/脚本），侧栏提供处理状态流转、PoC 脚本复测/AI 自适应复测/自动选择与最近复测结果，下方展示复测历史与编辑/删除入口；`FindingDetail` 重排为页头 + 主报告 + 侧边操作布局。
- 表格列宽：漏洞表格改为 `table-fixed` + 固定宽度（级别 88px / 状态 112px / 更新时间 144px / 操作 152px）+ `whitespace-nowrap`，仅漏洞名称列自适应并 `truncate`，操作列固定宽度完整显示；`tableHeadCellClass` 统一加入 `whitespace-nowrap`，成员/资产表格同步固定短列与 nowrap。
- 字体规范：`tableStyles` 表头 `12px font-medium`、正文 `13px font-normal`；`TablePagination` 去掉分页文案的等宽字体改为无衬线 `tabular-nums`；漏洞中心及列表/管理页清理普通中文/计数/时间上的 `font-mono`（仅保留 ID、URL、代码、请求包与脚本），描述正文统一 13px、对比度沿用加深后的浅色令牌（slate-900/800/600）；`SectionHeader` 描述字号收口为 13px。
- 测试：更新 `FindingsPage.test.tsx`（点击行/查看按钮跳转详情、无右侧详情面板、分页无等宽、表头 nowrap），新增 `FindingDetailPage.test.tsx`（返回列表、关联任务链接、五段式报告与复制按钮、状态流转/复测、未找到空状态）；`bash scripts/selfcheck.sh` 全绿（39 测试文件 / 199 项），`web` 容器已重建 healthy（`/findings/demo` 深链返回 200）。

## 渗透任务列表视觉精修 + 单卡片工具栏 + 多选批量删除

- 操作列减负：`IconButton` 新增 `bare` 变体（无边框，`size-7 p-1.5 rounded-md hover:bg-slate-100`，删除图标 `text-red-400` + 悬停浅灰底）；任务表 5 个操作图标全部改为 bare，操作列固定 172px 并 `whitespace-nowrap`，彻底避免表头「操作」与删除图标被裁切。
- 列宽与折行：任务表使用 `table-fixed`，任务名 168px 截断、状态 96px、验证模式 116px、漏洞 104px、时间 140px、Token 150px、操作 172px；Token 与状态/验证模式/漏洞/时间/操作全部 `whitespace-nowrap`，Token 不再在 `·` 处折行；列头排序文案精简为「创建 / 时长」并保留完整 aria/title。
- 布局合并：移除页面大标题与副标题，顶部改为轻量「当前任务 | 已归档」分段切换（按 `status === 'ARCHIVED'` 过滤、切换重置筛选/分页/勾选）；搜索/筛选/导入/新建与表格合并进同一张 `bg-white rounded-xl border border-slate-200/80` 卡片，工具栏以细分割线分隔；页面使用 `.workbench-light` 浅灰底工作台视觉；主按钮改为 `Button dark`（`bg-slate-900 hover:bg-slate-800 text-white`）；「允许漏洞验证」改为无边框淡琥珀微标（`bg-amber-50 text-amber-700`），「仅信息收集」为极浅灰微标。
- 分页与多选删除：`TablePagination` 支持可选每页条数下拉（任务页 10/20/50 条），文案为「第 X-Y 条 / 共 N 条」；任务表新增勾选框（含当前页全选/半选态，运行中等活动任务不可勾选），工具栏显示「批量删除（N）」，`DeleteEngagementDialog` 支持单/多目标任务确认与清理选项复用，逐条调用删除接口并汇总 Toast；新建/导入/编辑抽屉与删除弹窗同步浅色 `workbench-light` 表面。
- 测试：更新 `EngagementsCrud.test.tsx` 覆盖新增类名/Token nowrap/分页下拉/已归档切换/批量删除/单卡片与深色主按钮/模式微标；`bash scripts/selfcheck.sh` 全绿（39 测试文件 / 202 项），`web` 容器重建 healthy。

## 全站极简现代 SaaS 视觉统一（Global Design Tokens）

- 全局设计令牌：`AppShell` 根节点统一 `.workbench-light` 浅色作用域 + `bg-[#F8F9FA]` 主内容区；侧边栏/顶部栏改为白底细灰线；移除主题切换按钮；`CommandPalette`、`Toaster`、`SlideDrawer`、`Modal`、`LoginPage` 同步浅色作用域；页面统一 `p-6`。
- 按钮与语义色：`Button` 主操作（含 `buttonClass('primary')`、ConfirmDialog、登录/保存/新建等）统一 `bg-slate-900 hover:bg-slate-800 text-white rounded-lg`；次要/幽灵/危险按钮改用浅灰/淡红；`Badge` 普通/信息/强调 tone 统一灰阶 `bg-slate-100 text-slate-700`，仅保留严重级别/错误等语义色；`StatusPill` 改为灰底 + 语义状态圆点；`IconButton` 默认无边框极简图标（`size-7 p-1.5 rounded-md text-slate-600 hover:bg-slate-100 hover:text-slate-900`，删除 `text-red-400 hover:bg-red-50 hover:text-red-600`）；`SlideDrawer` 统一 70vw 宽抽屉（max 75vw / min 640px）。
- 页头与列表范式：`PageHeader`/`SectionToolbar` 移除冗长副标题；`Tabs` 改为轻量分段胶囊；FindingsPage 筛选栏并入表格白卡；SkillsPage 改为单卡片全宽列表 + 内联 KPI + `全部/已启用/已停用` 分段过滤；PlaybooksPage 改为全宽列表 + 宽抽屉编辑；RunnersPage 改为单卡片全宽列表 + 无边框图标操作；AssetsPage 筛选/统计/表格合并单卡片、资产类型/来源灰阶微标，点击行打开 `AssetDetailDrawer`（资产信息 + 关联漏洞）。
- 逐页去噪：Dashboard 指标改为独立轻边框极简卡片、最近任务/健康/快捷操作去嵌套框与彩色块；Tools 三个 Tab 去彩色标签/嵌套框，开关与图标操作极简；Settings 各 Section 去除配置项嵌套大框、改用留白与细分割线；所有 Monaco 编辑器强制浅色主题；保留纯 ID/URL/代码/脚本等宽字体，普通中文与统计使用无衬线 `tabular-nums`。
- 验证：补充资产行抽屉/详情与全局限定断言；`bash scripts/selfcheck.sh` 全绿（39 测试文件 / 203 项），`web` 容器重建 healthy。

## 归档 / 取消归档能力补齐（修复「已归档」无归档入口）

- 后端：`engagements` 新增 `archived_from_status` 列（迁移 `0006_engagement_archive_state`）用于保留归档前状态；`EngagementControlRequest.action` 扩展 `archive | unarchive`；`apply_archive_action`（`app/domain/services/engagement_archive.py`）校验活动状态（QUEUED/RUNNING/PAUSED/DEGRADED）不可归档，归档写入原状态并置 `ARCHIVED`，取消归档恢复原状态（缺失时回落 COMPLETED）；control 接口发布状态事件与审计；新增 `tests/test_engagement_archive.py` 覆盖归档/恢复/幂等/活动拦截/归档后禁止 resume。
- 前端：渗透任务表操作列新增「归档」与「取消归档」无边框图标按钮（活动状态禁用并提示，归档页显示取消归档），操作列宽度调整为 204px；工具栏支持「批量归档（N）/ 批量取消归档（N）」；归档/取消归档调用控制接口并刷新列表、清理勾选、Toast 提示。工作台顶栏同步新增「归档任务 / 取消归档任务」图标入口。OpenAPI 与 TS 类型已重新生成。
- 测试：前端新增任务行归档/取消归档/活动禁用与工作台顶栏归档测试；`bash scripts/selfcheck.sh` 全绿（39 测试文件 / 205 项），control-plane 与 web 容器已重建 healthy 且迁移生效。

## Token 三段式展示（入 · 缓 · 出）+ Prompt Cache 统计

- 后端采集：`LLMUsage`/`ProviderOutput`/`LLMInvocationRecord` 新增 `cached_tokens`（默认 0）；`llm_providers.py` 兼容解析 OpenAI/Responses `prompt_tokens_details.cached_tokens`、DeepSeek `prompt_cache_hit_tokens`、Anthropic `cache_read_input_tokens`、Gemini `cachedContentTokenCount`，缺失为 0；`ModelRouter` 透传并写入审计记录。
- 持久化与暴露：`_add_usage` 在 `engagement.token_usage` 累加 `cached_tokens` 并同步写入 `input_tokens`/`output_tokens` 别名（与 prompt/completion/total 并列），任务列表与详情接口原样返回；`CheckpointStateSnapshot` 新增 `branch_input_tokens/branch_cached_tokens/branch_output_tokens`，`checkpoint_event_data` 输出 `token_usage`（input/cached/output/total），`engagement.status` 事件携带最新 `token_usage`；脱敏白名单补充 `cached_tokens/input_tokens/output_tokens`。
- 前端统一：`lib/format.ts` 新增 `tokenUsageParts`（`formatTokenUsage` 输出 `入 184.3K · 缓 60K · 出 1.2M`，`formatCompactNumber` 支持 K/M/B）；新增共享组件 `TokenUsage`（`whitespace-nowrap tabular-nums`，标签与 `·` 为 `text-slate-500`，数字 `text-slate-900 font-medium`）。
- 展示覆盖：任务列表表头 `Token 用量` 精简为 `Token`（列宽 220px，表格 min-w 1190px）；工作台顶栏「任务战果」、左侧执行大纲（标题下独立 Token 行）、对话流 meta 栏、仪表盘最近任务列表统一替换为三段式；移除旧的 `compactTokenCount`。
- 测试：后端新增 `tests/test_cached_tokens.py`（9 项：各厂商缓存字段解析/缺失归零/审计透传/`_add_usage` 累加/检查点事件 payload/脱敏保留）；前端新增 `format.test.ts` 与 `TokenUsage.test.tsx`，更新任务列表/顶栏/大纲/对话流断言；`bash scripts/selfcheck.sh` 全绿（41 测试文件 / 209 项），`control-plane` 与 `web` 已重建 healthy。

## 多轮波次规划（Planner → Workers → Planner）+ 无限分支防呆

- 放开分支上限：`safety_policy.max_branches` 默认 `0`（不限制），校验改为 `>= 0`（`schemas.py` / `schemas_crud.py`）；`effective_max_branches` 返回 `max(0, parsed)` 不再裁剪到 1~12；`prepare_branch_specs` 仅 `max_branches>0` 时执行上限拦截；移除 dispatch 6/12 条隐性截断与 `MAX_BRANCHES_HARD`。
- 波次数据：`exploration_branches` 新增 `wave` 列（迁移 `0008_wave_planning`），`ExplorationBranchOut` 返回 `wave`；根检查点与计划 payload 写入 `wave/plan_round/dispatched_details`。
- 多轮闭环：`OrchestratorQueueMixin._run_wave_loop` 在每波 `PENDING/RUNNING` 分支跑完后调用 `_review_wave`，由 `wave_planning.py` 汇总本波阶段结论、新增线索/资产接口/凭证字段、确认与疑似漏洞及历史方向清单，注入 `strategist.v4` 的 `wave_context` 触发 Planner 复盘（`dispatch` 或 `finalize`）；Worker 分支仍禁止 `dispatch`，子分支收尾不再直接置任务 `COMPLETED`。
- 防空转：跨波次共用 `exploration_branches` 语义去重表，复盘派发方向全部重复/达到上限/空派发时直接收敛（`DUPLICATE_DIRECTIONS`/`BRANCH_LIMIT`/`EMPTY_DISPATCH`）；连续 2 个波次无新漏洞/线索/资产/凭证时强制 `NO_OUTPUT_SATURATION` 收敛；`engagement.status` 事件与复盘计划节点暴露 `wave_stats/new_clues/converged/convergence_reason`。
- 前端：`CreateEngagementDialog`/`EditEngagementDrawer` 默认 `0`、提示「留空或填 0 表示不限制（由规划引擎自动研判收敛）」、校验 `>=0`；`PlannerStream` 按 `第 N 轮规划/复盘规划` 展示多轮卡片、本轮汇总新线索、带 `第 N 波` 标记与跳转链接的 Worker 列表，收敛节点展示「本轮规划结论：不新增方向（攻击面已收敛）」、收敛依据与判定依据。
- 测试：新增 `tests/test_wave_planning.py`（多轮线索派发、重复派发收敛、连续无产出止损、Worker 禁止 dispatch、max_branches=0 与 schema 校验）；更新既有分支/自治/去重/探索测试；前端更新表单测试并新增 `PlannerStream.test.tsx`；`bash scripts/selfcheck.sh` 全绿（397 backend / 47 文件 246 frontend），`control-plane` 与 `web` 重建 healthy，迁移至 `0008_wave_planning`。

## Phase 1：结构化目标与约束 + 任务级范围规则（含 DENY）

- 数据模型：新增 `engagement_goals`（标题/漏洞类/状态 PENDING·IN_PROGRESS·ACHIEVED·BLOCKED/证据摘要）与 `engagement_constraints`（ALLOW·DENY / scope·vuln_rule·quota·auth·general / content / enabled）；`engagements` 增加 `scope_rules_initialized` 标记防止策略同步复活已删除规则；迁移 `0009_engagement_planning`。
- 范围规则修复与 CRUD：`derive_scope_rules()` 支持子句切分与否定上下文识别（禁止/不要/不得/排除/除外等不再误生成 ALLOW）；`normalize_scope_rule` 校验并规范化域名通配（`.gov.cn`→`*.gov.cn`）、CIDR、URL 正则与端口范围；新增 `/engagements/{id}/scope-rules` GET/POST/PATCH/DELETE，增删改后提交并调用 `sync_engagement_policy_to_runners` 向在线 Runner 热同步 SafetyGateway 策略。
- CRUD API：新增 `/engagements/{id}/goals` 与 `/engagements/{id}/constraints` 的 GET/POST/PATCH/DELETE，均带 RBAC 与审计；删除返回 `{id, deleted}`。
- Planner 首轮拆解：新增 `planning_intake.v1` 模板与 `StrategistRole.decompose()`；主分支首次启动若尚无目标/约束则自动调用 Planner 拆解 `description + safety_policy.note` 持久化为 Goals/Constraints，失败时确定性回退；写入 `planning_intake` 计划检查点并输出「已登记 N 条操作约束、M 条最终目标」摘要（PlannerStream 识别为「规划引擎 · 目标与约束登记」）。
- 结构化注入：`planning_service.load_planning_context` 每轮读取数据库 Goals（含状态）与启用 Constraints；`strategist.v5` / `operator.v4` 新增 `structured_goals` / `structured_constraints` 占位符；停用约束不注入且不再回退原始 note；子分支任务规则记忆同步改为启用约束文本。
- 前端：任务详情抽屉新增「任务详情 | 目标与约束」分段切换；`EngagementPlanningPanel` 拆为 `PlanningGoalSection` / `PlanningConstraintSection` / `PlanningScopeSection` 三个区块，支持目标状态胶囊与漏洞类标签、允许/禁止微标、启停/行内编辑/删除、范围规则拦截/允许快捷新增与编辑删除；OpenAPI/TS 类型已重新生成。
- 测试：新增 `tests/test_engagement_planning.py`（否定语境范围提取、Goals/Constraints CRUD、ScopeRule CRUD 与网关热同步、Planner 首轮拆解持久化与提示词注入、停用约束排除、回退登记）；新增 `EngagementPlanningPanel.test.tsx` 并扩展详情抽屉/PlannerStream 测试；`bash scripts/selfcheck.sh` 全绿（403 backend / 48 文件 252 frontend），`control-plane` 与 `web` 重建 healthy，迁移至 `0009_engagement_planning`。

## Phase 2：动态测绘入范围 + 规则变更自动唤醒规划

- 数据与配置：`safety_policy.auto_expand_scope` 布尔开关（默认 false）及校验/热更新白名单；新增 `ScopeRuleSource`（MANUAL/DERIVED/AUTO）与 `scope_rules.source` 列（迁移 `0010_dynamic_scope_plan_revision`）；`CheckpointNodeType` 新增 `PLAN_REVISION`。
- 动态范围闭环：`scope_service` 新增候选主机提取（过滤文件后缀假域名）、`DENY` 范围规则匹配、`engagement_constraints` 显式域名/语义关键词（医院/企业/政府）拦截与 `auto_expand_scope_hosts`；命中拦截则跳过，否则写入 AUTO 范围规则与资产库并返回新增资产；Orchestrator 在工具观测后自动调用，提交后经 `sync_policy_to_all_runners` / `_sync_policy_to_all_runners` 热同步 SafetyGateway。
- Planner 首轮拆解：`planning_intake.v1` 支持输出 `auto_expand_scope`，无固定域名的厂商/关键字测绘任务可自动开启；回退逻辑按测绘关键词推断。
- PLAN_REVISION 与自动唤醒：Goals/Constraints 增删改写入 `PLAN_REVISION` 检查点与 `engagement.plan_revision` 审计，payload 带修订摘要/详情；运行中任务仅落修订供下一轮波次复盘优先读取（`load_pending_plan_revisions` 注入波次上下文并免于饱和误收敛）；`COMPLETED`/`PAUSED` 任务新增/修改目标、启用或修改约束时自动切回 `RUNNING`，通过 `engine.start_wave_review` 直接进入 Planner 复盘审查并派发下一波 Workers（不使用 `cmd-*` 子分支）。
- 前端：`PlannerStream` 识别 `PLAN_REVISION` 展示「规划引擎 · 目标与约束修订」；「目标与约束」面板新增极简提示与「自动扩展范围」开关；范围规则列表为 `AUTO` 规则显示 `自动` 微标并提供「转为拦截」快捷操作；目标/约束区域提示下一轮规划生效与自动唤醒。
- 测试：新增 `tests/test_dynamic_scope_planning.py`（自动入范围+网关热同步、DENY 范围规则拦截、已完成任务新增目标自动唤醒并派发波次、暂停任务启用约束唤醒、运行中改写仅记录修订不唤醒）；前端扩展 `EngagementPlanningPanel.test.tsx`（自动微标/转为拦截/唤醒提示/自动扩展开关）；`bash scripts/selfcheck.sh` 全绿（408 backend / 48 文件 253 frontend），`control-plane` 与 `web` 重建 healthy，迁移至 `0010_dynamic_scope_plan_revision`。

## 内置 Skill 实战化重写（四阶段波次 SOP）

- 内置文档化：4 个核心内置 Skill 的正文从代码内嵌迁移为包内 Markdown 文档 `app/domain/services/builtin_skill_docs/{web-recon-baseline,vuln-verify-workflow,api-authz-audit,sast-triage-guide}.md`，由 `builtin_skills.py` 的 `load_builtin_skill_doc` 缓存读取；统一按「适用定位与边界 / 工具适配 / 阶段一起手探测 / 阶段二线索分流 / 阶段三深度利用与组合拳 / 阶段四止损收敛 / 真洞标准与低价值去噪 / 报告输出对齐」编写。
- 实战能力升级：对齐当前执行链路工具协议（`replay_http`、`execute_tool` argv 数组 JSON、MCP `mcp.<server>.<tool>`、去重/安全网关约束）；吸收 ARTEX api-recon 技法（JS chunk/harvest、SourceMap、Swagger/Actuator/Druid 敏感端点、参数逆向与隐式参数、鉴权三道门、角色矩阵与权限树）；各 Skill 输出简体中文五段式报告并附可复制 Burp Repeater/curl/脚本与铁证标准。
- 同步与平滑升级：`ensure_builtin_skills` 改为按内置定义匹配（名称 / key 标签）后原地更新 `description/content/tags`，保留原 `id` 与 `is_enabled` 启停状态；仅创建缺失项，绝不触碰用户 `manual`/`import_*` 的自定义 Skill（如 `src-hunt`）。新增启动同步 `sync_builtin_skills_for_all_workspaces` 并在 `main.lifespan` 调用，旧环境重启即平滑更新全部 workspace 内置 Skill；同步结束后释放启动循环连接池避免跨事件循环复用。
- 测试：`tests/test_m6_builtin_skills.py` 新增 3 项（四阶段 SOP 内容与工具适配校验、既有内置行原地升级并保留启停状态且不覆盖自定义 `src-hunt`、启动同步跨 workspace 升级）；`bash scripts/selfcheck.sh` 全绿（411 backend / 48 文件 253 frontend），`control-plane` 容器重建 healthy，数据库既有内置 Skill 已更新为实战 SOP 且 `src-hunt` 保持原样。

## P0 Harness 核心缺陷修复

- **READ_ONLY 与内部工具**：`replay_http` 权限调整为 `READ_ONLY`（可见且可调用，非只读方法/GraphQL 变更继续由 SafetyGateway 确定性拦截）；新增 `app/engine/internal_tools.py`，在 `load_engagement_extensions` 为 `search_assets`（工作空间隔离资产 DSL 查询）与 `memory_search`（经验记忆检索）绑定真实 handler。
- **状态机竞态与互斥**：`EngineRuntime` 新增 `has_active_run` / `ActiveRunExistsError`，`start_engagement` 与 `control_engagement` 的 `start/resume` 拒绝同任务并发编排器；`pause` 先提交 `PAUSED` 再取消任务，`_finalize_cancel` 排除 `PAUSED` 不再覆写为 `CANCELLED`；`aclose()` 优雅关闭将活跃任务置 `PAUSED`（`SERVER_SHUTDOWN`）可恢复；Fork/人工干预子分支收尾通过活跃运行检查避免主任务运行期间误结单。
- **网关策略隔离与节点路由**：`PolicyStore` 移除全局 `defaultID` 回退，缺少明确 `engagement_id` 一律 fail-closed；回放 HTTP/复测通过 `GetProxyConnectHeader` 透传任务头，`execute_tool` 沙箱通过代理 URL Basic 凭据与环境变量透传 `engagement_id`；`HubRunnerGateway` 的 `replay_http/execute_tool/execute_playbook` 统一按任务 `runner_selector` 选择节点。
- **硬编码清理**：清理 `exploration.py`、`http_evidence.py` 与 `strategist.v2-v5` 中 `/zcy-admin`、`zcy`、`vlib/elmplus` 等特定目标规则，恢复通用启发式策略。
- **验证**：新增 `tests/test_harness_p0_fixes.py`（READ_ONLY 实际调用三项工具、重复 start 拒绝、pause 不变 CANCELLED、aclose 保持 PAUSED、Fork 子分支不误结单、runner_selector 路由）及 Go 网关 fail-closed / 沙箱任务标识透传测试；`bash scripts/selfcheck.sh` 全绿（417 backend / 48 文件 253 frontend），`control-plane`、`web`、`runner` 容器重建并启动。

## P1 Harness 核心加固

- **结构化输出校验与修复**：新增 `app/engine/role_outputs.py` 定义 Strategist / Operator / Verifier 的 Pydantic 输出契约（action 枚举、必填字段、Verifier 确认态必填项、severity/confidence 取值）；`roles.py` 通用 `_call_json` 最多执行 2 次 Repair Turn（携带校验错误与输出契约反馈），重试耗尽才抛 `RoleOutputError`；修复调用 Token 会计入合并响应用量；`llm_router` 审计摘要持久化 `prompt_role` / `prompt_version`（成功与失败记录）。
- **鉴权上下文与会话态**：新增 `app/engine/session_state.py`，在 `CheckpointStateSnapshot` 增加 `session_state`（按 origin 保存 Cookie 与认证头）；`replay_http` 出站自动合并 `auth_context`（显式同名头优先），并从 `Set-Cookie` / Token JSON / 响应认证头自动吸收会话态供后续同源请求透传；分支快照继承会话态；检查点 SSE/API 输出与审计日志对 `auth_context`、`session_state` 及 Cookie/Bearer/JSON 凭据脱敏。
- **全局预算治理**：`engagements` 新增 `steps_used` / `budget_tokens_used`（迁移 `0011_global_budget_counters`，历史 token_usage 回填）；新增 `global_budget.py` / `orchestrator_budget.py`，以独立短事务原子累加全局 Token/步数并刷新内存对象；主分支与并发 Worker 共享全局限额，超限时 pause 当前分支/停止派发新波次并平滑收敛（`TOKEN_BUDGET_EXCEEDED` / `MAX_STEPS_EXCEEDED`），波次复盘同样受预算约束。
- **证据胶囊对象闭环**：`ReplayOutcome` 与 `HubRunnerGateway` 透传/查询 Runner 已上传证据的真实 `s3_object_key`；`verification_service` 持久化真实 MinIO 对象键，缺失时回退确定性对象键，不再写入 `runner://` 占位符；`.nmx` 归档正确打包真实证据 blob，复测链路保持不变。
- **重构与测试**：拆分 `orchestrator_branch.py`、`orchestrator_wave_review.py`、`verification_service.py`、`orchestrator_status.py` 等保持模块规模；新增 `tests/test_harness_p1_roles_session.py` 与 `tests/test_harness_p1_budget_evidence.py`（脏 JSON 修复成功/耗尽失败、Prompt 版本审计落库、auth_context 与 Set-Cookie/Token 透传、并发 Worker 全局 Token/步数止损、真实 MinIO 证据键与 `.nmx` 打包）；`bash scripts/selfcheck.sh` 全绿（428 backend / 48 文件 253 frontend），`control-plane`、`runner`、`web` 容器重建 healthy，迁移至 `0011_global_budget_counters`，节点会话正常。
