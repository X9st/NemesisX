# NemesisX 安全 IDE 工作台前端交互架构与组件契约规范 (v1.0)

## 1. 文档定位与设计哲学

本文档定义 **NemesisX** 前端工作台（`web/`，React 19 + Vite 6 + TypeScript 5.x）的信息架构、视觉与交互范式、实时数据流契约及组件拆分规范。

### 核心设计哲学（彻底告别传统多 Tab 后台）
1. **安全 IDE 交互范式**：将渗透测试评估战役（`Engagement`）视为一个动态演进的“工程项目”，采用类似 VS Code / JetBrains 的**可拖拽分屏（Allotment）+ 拓扑画布（XYFlow）+ 专业代码/报文编辑器（Monaco）**布局，彻底抛弃传统安全平台堆叠十几个平铺 Tab 的割裂体验。
2. **数据驱动与零水合负担**：纯客户端 SPA 架构，通过 OpenAPI 3.1 自动生成强类型 API SDK，结合 `TanStack Query` 管理服务端缓存与 `Zustand` 管理高频实时流（SSE）及 IDE 布局状态。
3. **RBAC 感知的渐进式界面**：前端路由与操作按钮严格绑定当前用户的 `Workspace` 角色权限（如 `SECURITY_AUDITOR` 自动隐藏“切换主动验证模式”、“Fork 分支”、“流量重放”等变更控件）。
4. **反“上帝文件”红线**：严禁出现超过 800 行的单文件页面。所有复杂视图必须按业务域垂直切片，拆分为容器组件、纯展示原子组件与自定义 Hooks。

---

## 2. 全局信息架构（IA）与导航层级

采用**极简左侧图标栏（Activity Bar，宽 56px）+ 顶部全局上下文栏（Topbar，高 48px）**的现代工作台框架：

* **顶部全局栏（Topbar）**：
  * 左侧：品牌标识 + **工作空间切换器（Workspace Switcher）** + 面包屑导航。
  * 中间：全局命令面板触发器（`Cmd/Ctrl + K`，支持快速跳转战役、执行资产 DSL 检索、切换主题）。
  * 右侧：全局活跃 Runner 节点健康指示灯、通知中心抽屉、用户头像与 RBAC 角色徽章。
* **左侧主导航（Activity Bar）**：
  1. **总览仪表盘 (`/dashboard`)**：安全态势 KPI、活跃战役状态、高危漏洞趋势、Token 消耗与 0-Token 复测节省成本统计。
  2. **评估战役 (`/engagements`)**：战役列表、快速创建向导（配置范围/安全模式/Runner 标签/可选 Git 源码）及进入**核心安全 IDE 工作台 (`/engagements/:eid`)**。
  3. **全局资产库 (`/assets`)**：支持类 SQL 资产检索 DSL 的高密度数据表、资产风险画像、外部资产同步任务管理。
  4. **漏洞中心 (`/findings`)**：跨战役漏洞聚合视图、状态流转看板、证据胶囊快速预览、一键 0-Token 复测与报告导出。
  5. **确定性剧本库 (`/playbooks`)**：管理由 AI 自动编译或手工编写的 `NemesisX YAML` 剧本，支持 Monaco 编辑器在线调试与 CI/CD Webhook 集成配置。
  6. **执行节点 (`/runners`)**：分布式 `nemesis-node` 节点列表、实时负载/心跳监控、生成一次性 `Bootstrap Token` 弹窗。
  7. **系统与工作空间设置 (`/settings`)**：成员与 RBAC 管理、凭证保险箱（Secret Vault）、LLM 路由池与健康状态、多渠道告警通知、不可篡改审计日志。

---

## 3. 核心视图规范：安全 IDE 工作台 (`/engagements/:eid`)

战役详情页是 NemesisX 最具辨识度的核心界面，采用 `Allotment` 实现**三栏可自由调整大小与折叠**的 IDE 布局：

```text
+-----------------------------------------------------------------------------+
| [战役标题] [模式徽章: READ_ONLY / ACTIVE] [控制: 启动/暂停/停止] [分支: main v] |
+-----------------------------------------------------+-----------------------+
|                                                     |                       |
|                  主视区 (Main Stage)                 |   检视器 (Inspector)   |
|         [拓扑画布 (XYFlow) | 时间线/对话视图]          |  [思维链][流量][源码]   |
|                                                     |                       |
|   (资产节点) ---> (SAST假设) ---> (探索分支)          |  Monaco Editor        |
|                         \                           |  GET /api/v1/orders   |
|                          +--> [Fork分支] -> (漏洞!)  |  Authorization: ...   |
|                                                     |  [修改并一键重放]       |
+-----------------------------------------------------+-----------------------+
| 底部抽屉 (Bottom Drawer - 可折叠): [实时流量瀑布流] [沙箱终端日志] [侧边提问 AI]  |
+-----------------------------------------------------------------------------+
```

### 3.1 顶部战役控制栏
* **物理护栏状态显性化**：用高对比度徽章实时展示当前 `operation_mode`（`READ_ONLY` 为安全蓝/绿，`ACTIVE_VERIFY` 为警示橙）。切换至 `ACTIVE_VERIFY` 时必须弹出二次确认框并提示将写入审计日志。
* **熔断器告警横幅**：当 `SafetyGateway` 触发 `TARGET_DEGRADED` 或 `WAF_DETECTED` 事件时，顶部平滑滑出告警条，提供“降速继续”、“切换 Runner 节点”或“暂停战役”快捷操作。

### 3.2 主视区：实时攻击路径拓扑画布（XYFlow）
* **自定义节点类型**：
  * `AssetNode`：展示目标域名/IP 与识别出的技术栈标签。
  * `SastHypothesisNode`：展示 Tree-sitter 提取的源码文件路径、行号与高危 Sink 类型。
  * `CheckpointNode`：展示智能体执行的每一步推理/工具调用摘要、耗时与 Token 消耗。
  * `FindingNode`：高亮脉冲边框，展示漏洞等级（CVSS）与验证状态。
* **会话时间旅行（Fork 分支）交互**：
  * 悬停或右键点击画布上任意历史 `CheckpointNode`，弹出快捷操作菜单：**“从此节点 Fork 新分支”**。
  * 弹窗允许专家填写 `branch_name`、注入覆盖指令（`instruction_override`）或临时覆盖 HTTP Header（如手工抓取的新 Cookie/JWT），提交后画布立即从该节点引出一条虚线分支并实时渲染新分支的并行探索轨迹。
* **视图一键切换**：支持在右上角切换为“线性时间线/对话视图”，满足偏好阅读文字流的用户习惯。

### 3.3 右侧检视器（Context-Aware Inspector）
点击画布任意节点时，右侧检视器自动联动加载对应详情（支持 Tab 切换）：
1. **思维链与状态（Thought & State）**：展示该节点的推理摘要、调用的工具参数/输出，以及该检查点的压缩记忆快照。
2. **原始流量与重放（Traffic & Replay）**：
   * 左右/上下分栏使用 **Monaco Editor** 渲染 HTTP Request 与 Response（内置自定义 `http-raw` 语法高亮，自动高亮漏洞匹配偏移量）。
   * 提供 **“编辑并重放（Send via Gateway）”** 按钮：专家可直接修改报文参数并点击发送，请求经由 `SafetyGateway` 执行并实时回显新响应。
3. **灰盒源码视图（Source Code，仅灰盒任务可见）**：使用只读 Monaco Editor 定位并高亮 `code_location` 指定的源码文件与行号。

### 3.4 底部抽屉（Bottom Drawer）
* **实时流量瀑布流（Live Traffic Stream）**：基于虚拟滚动（`@tanstack/react-virtual`）渲染经由 `SafetyGateway` 的实时请求流，支持按状态码、Host、是否被网关拦截（`OUT_OF_SCOPE` / `READ_ONLY_BLOCKED`）即时过滤。
* **沙箱终端日志**：流式输出当前活跃 Runner 沙箱的 `stdout/stderr`。
* **侧边提问面板（Side Questions）**：独立的轻量级悬浮/抽屉式聊天框，自动附带当前选中的画布节点上下文，专家可随时向 AI 提问而不干扰主战役执行。

---

## 4. 实时通信与状态管理契约

### 4.1 SSE 事件流订阅规范
前端通过单一长连接 `GET /api/v1/engagements/{eid}/events`（Server-Sent Events）接收控制面经由 NATS 转发的实时事件，并内置断线指数退避重连与 `Last-Event-ID` 断点续传：

| SSE 事件类型 (`event`) | 核心载荷 (`data`) | 前端状态更新动作 |
| :--- | :--- | :--- |
| `checkpoint.created` | `CheckpointNodeDTO` | 向 `useWorkbenchStore` 增量追加画布节点与边，触发自动布局微调 |
| `traffic.telemetry` | `TrafficSummaryDTO` | 写入底部流量环形缓冲区（前端默认保留最新 2000 条防内存溢出） |
| `tool.output.chunk` | `{ task_id, stream, text }` | 追加至底部终端日志面板 |
| `finding.discovered` | `FindingSummaryDTO` | 画布新增高亮 `FindingNode`，并弹出右上角 Toast 通知 |
| `gateway.alert` | `{ alert_type, host, detail }` | 激活顶部熔断/WAF 告警横幅 |
| `engagement.status` | `{ status, terminal_reason }` | 更新顶部状态徽章与控制按钮可用状态 |

### 4.2 状态分层规范
* **服务端异步状态（TanStack Query）**：所有列表页（战役、资产、漏洞、剧本、Runner、设置）及详情初始加载均由 `TanStack Query` 管理，统一配置 `staleTime` 与乐观更新（Optimistic Updates）。
* **高频实时与 UI 状态（Zustand）**：
  * `useWorkbenchStore`：管理当前画布的 `nodes`、`edges`、`selectedNodeId`、活跃 `branchName` 与底部流量缓冲区。
  * `useLayoutStore`：持久化用户的分屏比例、侧边栏折叠状态与暗黑/亮色主题偏好至 `localStorage`。

---

## 5. 关键专业组件契约

### 5.1 资产 DSL 检索栏 (`<AssetDslInput />`)
* 基于轻量化输入增强组件实现：输入字段名（如 `tech`、`risk`、`tag`）时弹出语法提示与合法操作符补全（`=`、`~`、`IN`、`>=`）。
* 实时调用防抖校验或前端轻量词法检查，语法错误时在输入框下方标红具体位置，提交后向 `POST /api/v1/workspaces/{wid}/assets/query` 发起检索。

### 5.2 0-Token 剧本编辑器 (`<PlaybookEditor />`)
* 封装 Monaco Editor，加载 `NemesisX Playbook YAML` 的 **JSON Schema**，提供字段自动补全、悬停文档提示与实时语法红线校验。
* 集成“试运行（Dry-Run / Retest）”按钮，右侧实时展示每一步 `steps` 的执行状态（通过/失败）、提取出的变量值及最终三态结论（`STILL_VULNERABLE` / `FIXED` / `INCONCLUSIVE`）。

---

## 6. 前端目录结构与工程红线

```text
web/src/
├── api/                        # OpenAPI 3.1 自动生成的强类型请求客户端与 DTO（禁止手改）
├── components/                 # 全局设计系统原子组件 (Button, Dialog, Badge, SplitPane, MonacoWrapper)
├── features/                   # 业务域垂直切片（高内聚）
│   ├── auth/                   # 登录、初始化引导、RBAC 权限守卫 (<RequirePermission />)
│   ├── dashboard/              # 态势仪表盘与 Token 成本图表
│   ├── workbench/              # 安全 IDE 工作台核心
│   │   ├── components/         # TopControlBar, AttackCanvas, InspectorPanel, BottomDrawer, ForkModal
│   │   ├── nodes/              # XYFlow 自定义节点组件 (AssetNode, CheckpointNode, FindingNode)
│   │   ├── hooks/              # useEngagementSSE, useCanvasLayout
│   │   └── store.ts            # useWorkbenchStore (Zustand)
│   ├── assets/                 # 资产表格、DSL 检索栏、外部同步配置
│   ├── findings/               # 漏洞中心、状态机流转、证据胶囊预览
│   ├── playbooks/              # 0-Token 剧本库与 Monaco YAML 编辑器
│   ├── runners/                # 分布式执行节点监控与 Bootstrap Token 生成
│   └── settings/               # 成员 RBAC、Secret Vault、LLM 路由池、通知渠道、审计日志
├── routes/                     # TanStack Router 声明式路由定义
└── styles/                     # Tailwind CSS v4 主题变量（默认深色安全极客风，支持亮色切换）
```

### Coding AI 编码验收红线
1. **零 `any` 约束**：`tsconfig.json` 必须开启 `strict: true`，所有组件 Props、Store 与 SSE 事件载荷必须具备精确 TypeScript 类型定义。
2. **文件行数上限**：单个 `.tsx` / `.ts` 文件严禁超过 **600 行**（绝对红线 800 行），超出必须拆分子组件或独立 Hook。
3. **性能防卡顿**：实时流量瀑布流与长日志列表必须使用虚拟滚动（`@tanstack/react-virtual`）；画布节点超过 50 个时禁用全量重排动画，采用增量定位渲染。
4. **安全与脱敏**：所有 Markdown 渲染（如漏洞描述、修复建议、AI 侧边回答）必须经过严格的 HTML 净化（如 `DOMPurify`），严禁使用未净化的 `dangerouslySetInnerHTML`，防止目标站点返回的恶意内容触发前端 XSS。