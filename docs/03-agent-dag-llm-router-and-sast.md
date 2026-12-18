# NemesisX 多智能体 DAG 编排、LLM 路由池、经验记忆与 SAST 联动规范 (v1.0)

## 1. 文档定位与设计目标

本文档定义 **NemesisX** 控制面（Python 3.12+ / FastAPI）的 AI 核心引擎架构。所有智能体编排、上下文管理、大模型调用与静态代码分析逻辑均位于 `services/control-plane/app/engine/` 与 `app/sast/` 目录下。

### 核心设计目标
1. **可回溯、可分叉的 DAG 执行模型**：彻底摒弃不可控的线性无限循环，将智能体的每一次推理与行动固化为不可变的检查点（Checkpoint），支持人机随时介入、暂停与时间旅行（Fork 分支）。
2. **高可用多模型路由**：通过统一的 `ModelRouter` 屏蔽底层模型差异，实现成本分级调度、健康探测、熔断降级与 Token 预算硬性控制。
3. **经验复利（Experiential RAG）**：将成功绕过手法与专家干预思路沉淀为向量化经验库，使平台随使用次数增加而持续进化。
4. **灰盒精准制导（SAST + DAST）**：利用静态 AST 解析提取隐藏路由与高危 Sink 点，指导动态智能体进行高命中率实网验证。

---

## 2. 多智能体角色分工与协作架构

系统摒弃“单个超级智能体包打天下”的做法，采用**职责隔离的四角色协同架构**。所有智能体的系统提示词必须通过版本化模板管理，严禁硬编码在业务代码或复用第三方开源项目原文。

| 角色标识 | 核心职责 | 默认模型档位 | 权限与工具边界 |
| :--- | :--- | :--- | :--- |
| **`Strategist`（规划官）** | 维护全局目标树、分解探测任务、根据新资产/SAST 假设/经验库动态调整优先级、汇总阶段性战报。 | 高推理能力模型（Tier-1） | 仅拥有**只读状态查询、任务派发、经验检索**工具，不直接执行外部探测命令。 |
| **`Operator`（执行官）** | 接收具体子任务（如“探测某 API 是否存在越权”），在沙箱内调用工具、发送受控 HTTP 请求并收集证据胶囊。 | 均衡速度与代码能力（Tier-2） | 可调用 Runner 沙箱工具、HTTP 重放、Playwright 与外部 MCP 工具，**所有出站流量强制经过 `SafetyGateway`**。 |
| **`Verifier`（审计官）** | 独立复核 `Operator` 提交的疑似漏洞与 `EvidenceCapsule`，剔除误报、评估 CVSS 等级，并触发 `PlaybookCompiler` 编译 0-Token 剧本。 | 高逻辑严谨度（Tier-1） | 拥有证据只读权与受限验证重放权，**禁止自行发明未验证的漏洞结论**。 |
| **`Compactor`（压缩官）** | 当分支上下文 Token 接近阈值时，将历史冗长输出压缩为结构化状态摘要（保留关键凭证、端点、已尝试失败路径）。 | 低成本高速模型（Tier-3） | 纯文本压缩，无外部工具权限。 |

---

## 3. DAG 检查点与会话时间旅行（Session Branching）

### 3.1 执行图模型
每次评估战役（`Engagement`）的推理轨迹均以有向无环图（DAG）形式存储在 `checkpoint_nodes` 表中：
* 每次工具调用完成、上下文压缩完成或收到人工干预指令，引擎都会生成一个新的不可变 `CheckpointNode`，并记录其 `parent_id` 与 `branch_name`（默认为 `main`）。
* 节点内 `state_snapshot` 保存**当前完整且自包含的推理状态**（活跃目标、已获认证上下文、工作记忆摘要、已尝试动作哈希表）。

### 3.2 会话分叉（Fork）流程
```mermaid
graph LR
    N1[C1: 初始侦察] --> N2[C2: 发现登录接口]
    N2 --> N3[C3: 尝试弱口令失败]
    N3 --> N4[C4: 放弃该路径 / main]
    
    N2 -.->|专家 Fork 分支<br/>注入 JWT Token| B1[C3': 携带 Token 探测 / branch-auth]
    B1 --> B2[C4': 发现 IDOR 漏洞]
```
1. 专家在工作台点击任意历史节点 `C2`，发起 `POST /api/v1/engagements/{eid}/checkpoints/{cid}/fork`，并传入可选的覆盖参数（如 `instruction_override` 或 `injected_headers`）。
2. 引擎从 `C2.state_snapshot` 反序列化出完整上下文，分配新的 `branch_name`（如 `branch-auth`），创建 `node_type = HUMAN_INTERVENTION` 的新节点挂在 `C2` 下。
3. 新分支可与 `main` 分支**并行调度**，共享工作空间的 `SafetyGateway` 限速与熔断器，但在推理记忆上完全隔离，互不污染。

### 3.3 防死循环与优雅终止机制
为防止智能体在死胡同中空耗 Token，编排引擎内置三重硬性刹车：
* **重复动作检测**：对每次 `Operator` 发起的工具调用参数做归一化哈希；若同一分支内连续出现 3 次相同动作且无新状态增量，强制中断该子任务并向 `Strategist` 报告 `STALLED`。
* **Token 与步数预算**：每个战役和每个子任务均可配置 `max_steps` 与 `max_tokens`；达到阈值时立即触发优雅收尾（`wrapup`），生成阶段性摘要并写入 `terminal_reason = TOKEN_BUDGET_EXCEEDED`。
* **全局取消传播（Cancel Cause）**：用户点击暂停/取消或 `SafetyGateway` 触发严重熔断时，引擎通过 `asyncio.TaskGroup` 取消令牌向所有活跃 Runner 广播中断信号，确保 3 秒内停止全部沙箱发包。

---

## 4. 上下文压缩（Compaction）与侧边提问（Side Questions）

### 4.1 渐进式上下文压缩策略
当单个分支的累计上下文达到所选模型窗口的 **70%** 时，自动触发 `Compactor`：
* **保留区（Pinned）**：战役目标、安全规则、已确认的认证凭证（Cookie/JWT）、已发现的高价值漏洞假设。
* **压缩区（Summarized）**：将早期的原始 HTML/JS 响应、冗长目录扫描输出提炼为**“已探明端点清单 + 已排除测试向量 + 关键报错特征”**。
* **冷归档**：被压缩的原始大文本仍可通过 `checkpoint_node_id` 与 S3 `EvidenceCapsule` 随时回查，模型如需复看细节可调用 `recall_checkpoint(node_id)` 工具按需拉取。

### 4.2 侧边提问（Side Questions）
支持安全专家在战役**运行期间**随时就当前画面向 AI 提问（例如：“刚才那个 403 响应里有没有泄露后端框架版本？”）：
* 侧边提问走独立的只读轻量化通道，**绝不污染主分支的推理上下文与 `checkpoint_nodes`**。
* 自动装配当前选中节点的压缩摘要与关联流量片段，严格控制单次问答的 Token 上限，实现毫秒级人机问答协同。

---

## 5. LLM 路由池、健康探测与容错重试

`ModelRouter` 位于 `app/engine/llm_router.py`，统一封装多供应商（OpenAI 兼容协议、Anthropic、Gemini、本地 Ollama/vLLM）调用：

1. **分级路由（Tiering）**：业务层只声明所需档位（`TIER_1_REASONING`、`TIER_2_WORKHORSE`、`TIER_3_FAST`），由路由池根据工作空间配置映射到具体端点与权重。
2. **健康检查与自动摘除**：
   * 实时维护每个模型端点的滑动窗口错误率与延迟（P95）。
   * 遇到 `429 Rate Limit` 或 `5xx` 错误时，先执行带抖动的指数退避重试（最多 2 次）；若连续失败超过阈值，自动将该端点标记为 `DEGRADED` 并冷却 60 秒，流量无缝切往备用端点。
3. **全链路审计记录**：每次 LLM 调用的请求元数据、延迟、Prompt/Completion Token 数、命中的端点 ID 及脱敏后的调用摘要统一异步写入审计表，支撑前端 Token 成本看板与问题回溯。

---

## 6. 跨任务经验记忆库（Experiential RAG）

### 6.1 经验沉淀闭环
当以下任一事件发生时，后台异步触发 `MemoryDistiller`：
* 一个漏洞状态变更为 `CONFIRMED`。
* 专家通过 `HUMAN_INTERVENTION` 成功引导 AI 突破了原本卡住的障碍。

提炼器会**自动剥离目标真实域名、IP 与敏感凭证**，生成结构化经验条目：
* `tech_fingerprints`：如 `["spring-security-5", "jwt", "nginx"]`
* `vuln_class`：如 `AUTH_BYPASS`
* `obstacle_summary`：如“常规路径穿越被 Nginx 400 拦截”
* `bypass_strategy_md`：脱敏后的通用绕过思路与验证逻辑

### 6.2 经验检索与注入
* 新战役完成基础指纹识别后，引擎使用 `pgvector` 对 `(tech_fingerprints + 当前任务目标)` 进行混合检索（标签过滤 + 余弦相似度 Top-5，阈值 `>= 0.78`）。
* 检索到的经验作为只读参考卡片注入 `Strategist` 的规划上下文，明确标注“仅供参考，需结合当前目标实际验证”。

---

## 7. 灰盒/白盒融合引擎（SAST + DAST 联动）

`services/control-plane/app/sast/` 实现轻量级多语言静态分析，与动态智能体形成闭环：

1. **AST 解析能力**：基于 `tree-sitter` 首批支持 **Python (FastAPI/Django/Flask)**、**Go (Gin/Echo/net/http)**、**Java (Spring Boot)** 与 **TypeScript/JS (Express/Next.js)**。
2. **三类核心提取器**：
   * **路由提取器**：还原完整 API 路径、HTTP 方法与请求参数结构，直接写入资产库（标记 `source = SAST_EXTRACTED`），彻底消除黑盒爬虫盲区。
   * **鉴权拓扑分析**：识别路由是否挂载了认证/鉴权中间件，将“敏感写接口且无鉴权”直接标为高优先级假设。
   * **高危 Sink 定位**：定位 SQL 字符串拼接、命令执行、未校验 URL 的 HTTP 客户端调用、反序列化等代码片段，输出 `{file_path, start_line, end_line, sink_type, snippet}`。
3. **联动派发机制**：提取结果以 `node_type = SAST_HYPOTHESIS` 注入战役 DAG，由 `Strategist` 优先派发 `Operator` 针对性构造 HTTP Payload，经 `SafetyGateway` 进行实网验证。

---

## 8. 工具目录与 MCP（Model Context Protocol）接入规范

* **声明式工具注册表**：所有内置工具与外部 MCP 工具均通过统一的 JSON Schema 描述输入输出参数、所需权限（`READ_ONLY` / `ACTIVE_VERIFY`）及超时时间。
* **模式联动过滤**：当战役处于 `READ_ONLY` 模式时，编排器不仅在网络层拦截写请求，也会在工具注册表中自动隐藏或禁用标注为高危变更的工具，实现“双重保险”。
* **外部 MCP 接入**：通过控制面或 Runner 上的 `mcphttp` 客户端支持 Streamable HTTP / SSE 协议接入第三方安全工具服务，动态发现工具列表并纳入统一的审计与超时控制。