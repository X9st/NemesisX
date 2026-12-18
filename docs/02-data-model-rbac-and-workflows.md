# NemesisX 数据模型、多租户 RBAC 与资产/漏洞工作流规范 (v1.1)

## 1. 文档定位与建模原则

本文档是 **NemesisX** 控制面（Python / FastAPI + PostgreSQL 16 + `pgvector`）的领域数据与业务工作流规范。所有 Coding AI 在使用 SQLAlchemy 2.0 (Async) 与 Alembic 编写模型和迁移脚本时，必须严格遵循以下原则：

1. **强租户隔离（Tenant-First）**：除系统级全局表（如 `users`、`system_settings`）外，所有业务核心表必须强制包含 `workspace_id` 外键，并在仓储层（Repository）默认注入租户上下文过滤，从代码底层杜绝越权访问（IDOR）。
2. **主键与时间规范**：所有主表统一采用 **UUIDv7** 作为主键（兼具全局唯一性与时间有序索引性能）；所有表必须包含 `created_at`、`updated_at`（UTC `TIMESTAMPTZ`），核心业务表支持 `deleted_at` 软删除。
3. **敏感字段加密落盘**：数据库中的 API Key、Git Token、目标认证凭证、Webhook 密钥必须使用 **AES-256-GCM** 应用层加密存储，密文以 `enc:v1:<base64>` 格式落盘，禁止明文存储与日志打印。
4. **冷热数据分离**：结构化元数据、索引字段与向量特征存入 PostgreSQL；大体积原始 HTTP 流量包、截图、源码归档包与任务导出包存入 S3/MinIO，数据库仅保存不可变的对象键（`object_key`）与 SHA-256 校验和。

---

## 2. 多租户与企业级 RBAC 权限规范

### 2.1 角色层级定义
系统采用 **系统级角色 + 工作空间级角色** 的双层 RBAC 模型：

| 角色标识 | 作用域 | 核心权限边界 |
| :--- | :--- | :--- |
| `SYSTEM_ADMIN` | 全局 | 管理所有工作空间、全局 LLM 路由池配置、全局 Runner 集群注册、系统级审计与版本更新。 |
| `WORKSPACE_OWNER` | 工作空间 | 管理当前工作空间成员与角色、配置外部资产同步、修改全局通知渠道、删除评估战役与归档包。 |
| `REDTEAM_OPERATOR` | 工作空间 | 创建/启动/暂停/干预评估战役、Fork 思维分支、编辑范围与安全模式、手动重放流量、确认/变更漏洞状态、执行复测。 |
| `SECURITY_AUDITOR` | 工作空间 | **严格只读**：查看仪表盘、战役拓扑图、漏洞详情、证据胶囊与报告导出；禁止发起扫描、修改范围或查看明文凭证。 |

### 2.2 权限校验矩阵（关键操作示例）
FastAPI 路由层必须通过声明式依赖注入（如 `Depends(require_permission("engagement:mutate"))`）统一拦截：

| 权限码 | OWNER | OPERATOR | AUDITOR | 强制审计日志 |
| :--- | :---: | :---: | :---: | :---: |
| `workspace:manage_members` | ✅ | ❌ | ❌ | 是 |
| `engagement:create_and_run` | ✅ | ✅ | ❌ | 是 |
| `engagement:switch_active_mode` | ✅ | ✅ | ❌ | **是（高危）** |
| `engagement:fork_branch` | ✅ | ✅ | ❌ | 是 |
| `finding:triage_status` | ✅ | ✅ | ❌ | 是 |
| `playbook:execute_retest` | ✅ | ✅ | ❌ | 是 |
| `evidence:export_raw` | ✅ | ✅ | ✅ | 是 |
| `vault:manage_secrets` | ✅ | ❌ | ❌ | **是（高危）** |

### 2.3 不可篡改审计日志（`audit_logs`）
* 所有标明“强制审计”的操作，必须在同一数据库事务或可靠的异步事件管道中写入 `audit_logs`。
* 记录字段：`id`, `workspace_id`, `actor_user_id`, `actor_ip`, `action`（如 `engagement.mode.changed`）, `resource_type`, `resource_id`, `before_snapshot` (JSONB，已脱敏), `after_snapshot` (JSONB，已脱敏), `created_at`。
* 应用层严禁提供针对 `audit_logs` 的 `UPDATE` 或 `DELETE` 接口。

---

## 3. 核心实体关系模型（ER 架构）

```mermaid
erDiagram
    WORKSPACE ||--o{ WORKSPACE_MEMBER : has
    USER ||--o{ WORKSPACE_MEMBER : joins
    WORKSPACE ||--o{ ASSET : owns
    WORKSPACE ||--o{ ENGAGEMENT : contains
    WORKSPACE ||--o{ RUNNER_NODE : binds
    WORKSPACE ||--o{ LLM_ENDPOINT : configures
    WORKSPACE ||--o{ NOTIFICATION_CHANNEL : notifies
    WORKSPACE ||--o{ EXPERIENCE_MEMORY : accumulates

    ENGAGEMENT ||--o{ SCOPE_RULE : enforces
    ENGAGEMENT ||--o{ CHECKPOINT_NODE : tracks_dag
    ENGAGEMENT ||--o{ SIDE_QUESTION : answers
    ENGAGEMENT ||--o{ FINDING : discovers
    ENGAGEMENT }o--o{ ASSET : targets

    FINDING ||--o{ EVIDENCE_CAPSULE : attaches
    FINDING ||--o| PLAYBOOK : compiles_to
    FINDING ||--o{ RETEST_RUN : verifies_via
    PLAYBOOK ||--o{ RETEST_RUN : executed_by
```

### 3.1 核心逻辑表结构规范

#### 1. 身份与工作空间域
* **`users`**：`id`, `email` (Unique), `password_hash` (Argon2id), `display_name`, `is_system_admin`, `is_active`, `last_login_at`。
* **`workspaces`**：`id`, `slug` (Unique), `name`, `quota_config` (JSONB: 最大并发战役数、月度 Token 上限), `created_at`。
* **`workspace_members`**：`workspace_id`, `user_id`, `role` (Enum), 联合唯一索引 `(workspace_id, user_id)`。
* **`secret_vault`**：`id`, `workspace_id`, `name`, `secret_type` (`LLM_KEY` / `GIT_TOKEN` / `TARGET_AUTH` / `WEBHOOK_SECRET`), `encrypted_payload` (Text), `metadata` (JSONB，非敏感描述)。

#### 2. 资产与范围围栏域
* **`assets`**：
  * `id`, `workspace_id`, `asset_type` (`DOMAIN` / `IP` / `CIDR` / `WEB_APP` / `API_ENDPOINT` / `GIT_REPO`), `identifier` (如 `https://api.example.com`), `normalized_host`, `port`。
  * `tech_stack` (JSONB 数组，如 `["nginx", "spring-boot", "postgresql"]`)，`tags` (TEXT[] + GIN 索引)，`custom_attrs` (JSONB)。
  * `source` (`MANUAL` / `DISCOVERED` / `EXTERNAL_SYNC` / `SAST_EXTRACTED`), `external_ref_id`, `risk_score` (Float), `last_seen_at`。
  * 唯一约束：`(workspace_id, asset_type, identifier)`，用于多分支与外部同步的原子 `UPSERT`。
* **`scope_rules`**：
  * `id`, `engagement_id`, `rule_effect` (`ALLOW` / `DENY`), `match_type` (`CIDR` / `DOMAIN_WILDCARD` / `URL_REGEX` / `PORT_RANGE`), `pattern` (String), `priority` (Int，**`DENY` 规则永远优先于 `ALLOW`**)。

#### 3. 评估战役与思维分支域
* **`engagements`**：
  * `id`, `workspace_id`, `name`, `description`, `status` (`DRAFT` / `QUEUED` / `RUNNING` / `PAUSED` / `DEGRADED` / `COMPLETED` / `FAILED` / `CANCELLED` / `ARCHIVED`)。
  * `operation_mode` (`READ_ONLY` / `ACTIVE_VERIFY`)，`runner_selector` (JSONB 标签选择器)。
  * `source_code_ref` (JSONB，可选：关联的 Git 仓库地址、分支、Commit Hash 或 S3 源码包 Key)。
  * `safety_policy` (JSONB：最大 QPS、熔断阈值、允许的 HTTP 方法白名单、WAF 退避策略)。
  * `terminal_reason` (String，结构化终止原因码，如 `USER_CANCELLED` / `TOKEN_BUDGET_EXCEEDED` / `TARGET_CIRCUIT_BROKEN`)。
  * `token_usage` (JSONB：累计 prompt/completion tokens 及估算成本)。
* **`checkpoint_nodes`**（支持会话时间旅行的 DAG 节点表）：
  * `id`, `engagement_id`, `parent_id` (自引用 UUID，根节点为 NULL), `branch_name` (String, 默认 `main`)。
  * `node_type` (`PLAN` / `TOOL_CALL` / `SAST_HYPOTHESIS` / `COMPACTION` / `HUMAN_INTERVENTION` / `FINDING_DISCOVERY`)。
  * `state_snapshot` (JSONB：当前压缩后的上下文摘要、变量池、活跃目标列表)，`payload` (JSONB：该步具体输入输出)。
  * `llm_call_id` (可选外键，关联 `llm_invocation_logs.id`)。
* **`side_questions`**（独立于主推理链的侧边提问持久化表）：
  * `id`, `workspace_id`, `engagement_id`, `checkpoint_node_id` (锚定的画布节点), `asked_by_user_id`, `question_md`, `answer_md`, `llm_call_id`, `created_at`。

#### 4. 漏洞、证据胶囊与确定性剧本域
* **`findings`**：
  * `id`, `workspace_id`, `engagement_id`, `asset_id`, `checkpoint_node_id` (发现该漏洞的精确思维节点)。
  * `fingerprint` (SHA-256 哈希，联合唯一索引 `(workspace_id, fingerprint)` 用于同工作空间内自动去重与归并)。
  * `title`, `vuln_class` (如 `CWE-89`, `IDOR`, `SSRF`), `severity` (`CRITICAL` / `HIGH` / `MEDIUM` / `LOW` / `INFO`), `cvss_score` (Float)。
  * `status` (`TRIAGING` / `CONFIRMED` / `FALSE_POSITIVE` / `RISK_ACCEPTED` / `REMEDIATING` / `FIXED` / `REOPENED`)。
  * `description_md`, `remediation_md`, `code_location` (JSONB，可选：灰盒/白盒关联的 `file_path`, `start_line`, `end_line`, `snippet`)。
* **`evidence_capsules`**：
  * `id`, `finding_id`, `capsule_type` (`HTTP_TRAFFIC` / `BROWSER_SCREENSHOT` / `COMMAND_OUTPUT` / `SAST_TRACE`)。
  * `s3_object_key`, `sha256_checksum`, `summary_meta` (JSONB：如 HTTP Method、URL、Status Code、高亮匹配偏移量，便于前端免下载快速预览)。
* **`playbooks`**（0-Token 确定性验证剧本）：
  * `id`, `workspace_id`, `finding_id`, `format` (`NEMESIS_YAML` / `PYTHON_ASSERT` / `PLAYWRIGHT_SCRIPT`)。
  * `script_content` (Text), `version` (Int), `is_verified` (Boolean), `last_run_status`。
* **`retest_runs`**：
  * `id`, `finding_id`, `playbook_id` (可空), `execution_mode` (`DETERMINISTIC_PLAYBOOK` / `AI_ADAPTIVE_FALLBACK`)。
  * `result` (`STILL_VULNERABLE` / `FIXED` / `INCONCLUSIVE` / `ERROR`), `token_cost` (Int，确定性模式强制为 0), `evidence_capsule_id`, `triggered_by_user_id`。

#### 5. 跨任务经验向量库（`pgvector`）
* **`experience_memories`**：
  * `id`, `workspace_id` (可空，支持工作空间私有经验或全局共享经验)。
  * `tech_fingerprints` (TEXT[]), `vuln_class`, `obstacle_summary`, `bypass_strategy_md` (脱敏后的结构化经验)。
  * `embedding` (`VECTOR(1536)` + HNSW 余弦相似度索引)，`confidence_score` (Float), `usage_count` (Int)。

#### 6. 执行节点、LLM 路由池与告警通知域
* **`runner_nodes`**：
  * `id`, `workspace_id` (可空，NULL 表示全局共享执行节点), `name`, `labels` (JSONB，如 `{"zone": "intranet", "cap": ["docker", "playwright"]}`)。
  * `status` (`ONLINE` / `OFFLINE` / `DRAINING`), `cert_fingerprint` (SHA-256), `metrics` (JSONB：CPU/内存水位、活跃沙箱数), `last_heartbeat_at`。
* **`runner_bootstrap_tokens`**：
  * `id`, `workspace_id` (可空), `token_hash` (SHA-256), `preset_labels` (JSONB), `expires_at`, `used_at`, `created_by_user_id`。
* **`llm_endpoints`**：
  * `id`, `workspace_id` (可空，NULL 为全局默认路由池), `name`, `provider` (`OPENAI_COMPAT` / `ANTHROPIC` / `GEMINI` / `OLLAMA`), `tier` (`TIER_1_REASONING` / `TIER_2_WORKHORSE` / `TIER_3_FAST`)。
  * `base_url`, `model_name`, `secret_vault_id` (外键关联加密 API Key), `weight` (Int), `health_status` (`HEALTHY` / `DEGRADED` / `DISABLED`), `cooldown_until`。
* **`llm_invocation_logs`**：
  * `id`, `workspace_id`, `engagement_id` (可空), `endpoint_id`, `role` (`STRATEGIST` / `OPERATOR` / `VERIFIER` / `COMPACTOR` / `SIDE_QUESTION`)。
  * `prompt_tokens`, `completion_tokens`, `estimated_cost_usd` (Numeric), `latency_ms`, `status` (`SUCCESS` / `RATE_LIMITED` / `ERROR`), `redacted_summary` (JSONB), `created_at`。
* **`notification_channels`**：
  * `id`, `workspace_id`, `name`, `channel_type` (`FEISHU` / `DINGTALK` / `WECOM` / `SLACK` / `EMAIL` / `WEBHOOK`), `config_json` (JSONB，非敏感配置), `secret_vault_id` (外键关联 Webhook/签名密钥/SMTP 凭证), `is_enabled`。
* **`notification_rules`**：
  * `id`, `workspace_id`, `channel_id`, `event_types` (TEXT[]，如 `["finding.confirmed", "gateway.degraded"]`), `min_severity` (Enum，可选), `is_enabled`。

---

## 4. 资产检索 DSL 与外部同步规范

### 4.1 资产检索 DSL 语法规范
为支持安全团队在海量资产中快速筛选目标，后端必须实现一个安全的 **AST 解析器（严禁直接拼接 SQL）**，将用户输入的查询字符串编译为 SQLAlchemy 参数化查询条件。

* **支持字段**：`type`, `host`, `port`, `tag`, `tech`, `source`, `risk`, `has_finding`。
* **支持操作符**：`=` (精确), `!=`, `~` (包含/模糊), `>`, `<`, `>=`, `<=`, `IN (...)`。
* **逻辑连接符**：`AND`, `OR`, `NOT` 及括号分组 `(...)`。
* **查询示例**：
  ```text
  (type = "WEB_APP" OR type = "API_ENDPOINT") AND tech ~ "spring" AND tag IN ("prod", "external") AND risk >= 7.0
  ```
* **安全约束**：AST 深度限制最大为 6 层，单次查询条件数不超过 20 个，防止恶意构造复杂查询导致数据库拒绝服务。

### 4.2 外部资产同步插件契约（`AssetSyncProvider`）
通过抽象插件接口支持对接外部资产测绘与管理平台（如 FOFA、Shodan、企业 CMDB、AWS/Aliyun 云资产 API）：
* 同步任务采用 **增量 Upsert** 策略，以 `(workspace_id, asset_type, identifier)` 为冲突键。
* 外部同步配置中的目标 URL 必须通过 **SSRF 防护校验器**（解析 DNS 后禁止指向回环、链路本地及云厂商元数据地址 `169.254.169.254`）。

---

## 5. 漏洞全生命周期工作流规范

### 5.1 漏洞状态机（Finding Lifecycle）

```mermaid
stateDiagram-v2
    [*] --> TRIAGING : AI 发现并提交证据胶囊
    TRIAGING --> CONFIRMED : 专家确认 / 高置信度自动确认
    TRIAGING --> FALSE_POSITIVE : 判定误报
    TRIAGING --> RISK_ACCEPTED : 业务接受风险

    CONFIRMED --> REMEDIATING : 研发认领修复
    CONFIRMED --> FIXED : 确定性复测通过

    REMEDIATING --> FIXED : 确定性复测通过 (0 Token)
    REMEDIATING --> REOPENED : 复测仍存在漏洞

    FIXED --> REOPENED : 回归测试 / CI 流水线复现
    REOPENED --> REMEDIATING : 重新指派修复
```

### 5.2 自动化复测与 0-Token 闭环规则
1. **自动编译触发**：当漏洞进入 `CONFIRMED` 状态时，系统异步向 NATS 发布 `finding.confirmed` 事件，触发 `PlaybookCompiler` 将关联的 `EvidenceCapsule` 编译为确定性剧本并执行一次自检（Self-Verify），确认可稳定复现后标记 `is_verified = true`。
2. **复测执行策略**：
   * 当用户点击“复测”或外部 CI/CD 调用复测 Webhook 时，优先调度 `DETERMINISTIC_PLAYBOOK` 模式。
   * 若剧本返回明确的漏洞特征匹配，状态保持/变更为 `REOPENED`；若目标接口返回预期拦截/修复响应，状态变更为 `FIXED`。
   * 若剧本因前置认证失效或接口路径变更返回 `INCONCLUSIVE`，系统可按策略提示用户或自动降级为 `AI_ADAPTIVE_FALLBACK` 模式唤醒智能体重新探索并更新剧本版本。

---

## 6. 战役归档与跨实例迁移规范

支持将已结束的 `Engagement` 打包为可离线保存或跨环境导入的 **`.nmx` 归档包**（本质为标准 ZIP 压缩包）：
* **包内结构**：
  * `manifest.json`：格式版本号、导出时间、NemesisX 版本、完整性 SHA-256 清单。
  * `data/engagement.json`、`data/assets.json`、`data/checkpoints.json`、`data/findings.json`、`data/playbooks.json`（所有关联凭证默认**强制脱敏剥离**，绝不随包导出）。
  * `blobs/<sha256>`：从 S3 拉取的不可变证据胶囊原始文件。
* **导入恢复（Restore）**：导入时自动校验 `manifest.json` 的所有文件哈希，重新生成当前目标 `workspace_id` 下的映射 ID（防止主键冲突），并将 `blobs/` 上传至目标实例的 S3 存储。

---

## 7. 核心 REST API 与 SSE 契约规范（v1）

所有接口统一前缀 `/api/v1`，响应体采用一致的信封结构（`{"data": ..., "meta": {"request_id": "...", "pagination": ...}}`），错误响应遵循 **RFC 9457 (Problem Details for HTTP APIs)**。

| 资源域 | 方法与路径 | 职责说明 |
| :--- | :--- | :--- |
| **工作空间** | `GET / POST /api/v1/workspaces` | 列出当前用户所属工作空间 / 创建工作空间 |
| **资产检索** | `POST /api/v1/workspaces/{wid}/assets/query` | 使用资产 DSL 进行分页筛选与聚合统计 |
| **评估战役** | `POST /api/v1/workspaces/{wid}/engagements` | 创建战役（绑定资产/范围/安全策略/源码引用） |
| **战役控制** | `POST /api/v1/engagements/{eid}/control` | 统一状态控制接口（`start` / `pause` / `resume` / `cancel`） |
| **实时事件流** | `GET /api/v1/engagements/{eid}/events` | SSE 实时推送流（支持 `Last-Event-ID` 断点续传） |
| **思维分支** | `POST /api/v1/engagements/{eid}/checkpoints/{cid}/fork` | 从指定检查点分叉出新分支并注入人工干预指令 |
| **流量重放** | `POST /api/v1/engagements/{eid}/replay` | 专家编辑原始 HTTP 报文并经由 `SafetyGateway` 执行单次重放 |
| **侧边提问** | `POST /api/v1/engagements/{eid}/side-questions` | 针对当前画布节点发起只读 AI 问答并持久化至 `side_questions` |
| **漏洞管理** | `PATCH /api/v1/findings/{fid}/status` | 流转漏洞状态（自动触发剧本编译与通知事件） |
| **漏洞复测** | `POST /api/v1/findings/{fid}/retests` | 触发 0-Token 剧本复测或 AI 自适应复测 |
| **战役归档** | `POST /api/v1/engagements/{eid}/archive` | 异步生成 `.nmx` 归档包并返回下载签名链接 |