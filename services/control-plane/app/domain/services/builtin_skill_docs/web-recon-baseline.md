# Web 攻击面测绘与信息收集（第一波起手实战 SOP）

## 适用定位与边界
本 Skill 是 Planner 首轮规划与第一波 Worker 的通用起手方法论，适用于 READ_ONLY 与 ACTIVE_VERIFY 两种模式：
- READ_ONLY：只允许 GET/HEAD 与被动/只读探测，不发送 POST/PUT/PATCH/DELETE。
- ACTIVE_VERIFY：可在授权范围内做最小验证，但仍以“先测绘、后定向验证”为原则，不做破坏性写入或批量爆破。
- 范围纪律：所有目标必须命中任务 ALLOW 范围且不命中 DENY 规则/约束；越界、被 SafetyGateway 拦截或需要登录且无凭证的目标，记录 blocked_reason 后交由 Planner 决策，不反复重试。
- 角色纪律：只有 Planner 负责派发方向。Worker 只完成本方向侦察与验证，把新发现的高价值线索写清楚（域名、URL、参数、JS 文件、鉴权信息、响应特征），供下一轮 Planner 复盘派发新波次。

## 工具适配（优先使用，减少试错）
- 单次 HTTP 请求优先用 `replay_http`：`{"method":"GET","url":"https://target.example/","headers":{},"body":""}`；它自动经过 SafetyGateway 并记录流量证据。
- 证书/路径/编码/大文件或批量处理使用 `execute_tool`，参数必须是 argv 数组：
  `{"tool_name":"curl","arguments_json":"[\"-sS\",\"-D\",\"-\",\"https://target.example/\"]"}`
  禁止 `{"command":"..."}`、管道 `|`、重定向 `>`、`bash -c`、换行或空字节；需要组合处理时拆成多次工具调用。
- 已挂载的 MCP 工具直接用 `mcp.<server>.<tool>` 名称调用，先用其 schema 确认字段，不猜测参数；MCP 结果同样要把关键主机、接口、凭证线索写入观测。
- 重复请求会被编排器去重拦截：同一 Method+URL+关键参数不重放；需要对比时改变参数、路径、方法或请求头，并在 rationale 说明差异。

## 阶段一：起手探测（基线、指纹与入口面）
1. 建立基准响应：对首页与关键入口各发一次 `replay_http` GET，记录状态码、响应长度、标题、关键响应头（Server/X-Powered-By/Set-Cookie/Content-Type/CSP 仅作指纹不做漏洞）、跳转链与响应摘要，作为后续所有差异对比基线。
2. 站点公开入口：获取 `/robots.txt`、`/sitemap.xml`、`/favicon.ico`、`/manifest.json`、`/.well-known/security.txt`，提取路径、子域、静态资源前缀与站点标识。
3. 技术栈与 WAF/CDN 识别：根据响应头、Cookie 名、HTML 特征、静态资源路径、错误页样式判断框架/中间件/反向代理/WAF；记录正常 403/429 与 WAF 拦截页特征，避免把 WAF 页当作业务响应。
4. 认证面基线：定位登录/注册/SSO/验证码/找回密码入口，确认匿名可达页面与需登录页面的边界；只使用任务提供的测试账号，不猜密码、不爆破验证码。
5. 前端 JS 资产测绘：
   - 从 HTML 提取 `<script src>`、`<link rel="modulepreload/stylesheet">`、importmap、webpack/Vite/Next 运行时 manifest，整理入口 bundle 与懒加载 chunk 清单。
   - 使用 `replay_http` 或 `execute_tool`（curl 保存或只读输出）获取每个 JS/chunk；大文件不要整段塞进上下文，只保留接口路径、参数名、请求封装与错误信息摘要。
   - 重点搜索：API 前缀与版本（`/api`、`/api/v1`、`/rest`、`/graphql`、`/rpc`）、路由表、请求拦截器、鉴权头/Token 存储键、隐藏参数、内网域名、对象存储地址、WebSocket/SSE 端点。
   - 密钥与敏感配置线索：搜索 `Authorization`、`Bearer`、`apiKey`、`api_key`、`secret`、`token`、`accessKey`、`password`、`jdbc:`、`oss/` 等上下文；只记录位置与摘录，不在报告中扩散无关真实密钥，发现可用凭证写入高价值线索供 Planner 复核。
   - 检查 SourceMap（`.map`）、公开源码/备份/.git/Dockerfile/Actuator env 等暴露；命中时只做最小读取确认，不批量下载。
6. 目录与敏感端点探测：
   - 优先低噪声路径：`/swagger-ui.html`、`/swagger-ui/`、`/v2/api-docs`、`/v3/api-docs`、`/doc.html`、`/knife4j/**`、`/actuator`、`/actuator/health`、`/druid/index.html`、`/graphql`、`/graphiql`、`/api-docs`、`/openapi.json`、`/admin`、`/login`、`/upload`、`/download`、`/export`、`/health`、`/metrics`。
   - 使用小字典、低并发、可解释的探测节奏；每个路径最多尝试有限变体（有无斜杠、常见后缀），不进行无边界目录爆破。
   - 对 200/401/403/500 的响应做正文/长度/标题差异判断，记录真实可用入口而非仅看状态码。

## 阶段二：线索分流（高价值 vs 噪声）
把阶段一结果写入结构化线索（kind/value），并分为：
- 高价值（优先建议 Planner 发起下一波深挖）：可用 API/Swagger/OpenAPI、JS 中隐藏的后台/内部接口、GraphQL/WebSocket、上传/下载/导出/搜索排序/批量接口、硬编码凭证或 Token、后台登录/管理入口、Actuator/Druid/调试入口、对象存储/源码泄露。
- 中价值（可用于组合验证）：登录流程、错误回显差异、版本/框架信息（仅辅助指纹）、普通业务表单。
- 低价值水洞（直接放弃，不单独消耗波次）：只有首页静态壳、通用 404、公开静态附件下载、仅缺少安全响应头/CSP、仅 Server 版本横幅、用户名枚举、无回显的盲猜、未证明影响的公开信息、与授权范围无关的第三方 CDN 资源。
分流结果用简洁清单回写：入口、方法、参数、鉴权需求、证据 URL/状态码、建议 Worker 方向；不要自行派发子流程，也不要重复同一主题方向。

## 阶段三：深度利用与组合拳（在授权范围内）
围绕高价值线索形成可验证假设并交给当前 Worker 目标执行，或为下一波 Planner 提供精准方向：
- 泄露的 API 前缀/隐藏路由 → 枚举接口方法、参数位置（query/path/body/header）、响应字段与鉴权要求，记录需登录/匿名边界。
- 硬编码 Token/Key/账号 → 只做最小验证（调用同一 API 或受保护接口确认是否有效），有效则整理成“凭证接管/越权”方向，交给 `api-authz-audit` 继续验证。
- 上传/下载/导出/搜索/排序接口 → 分别形成上传、路径穿越、越权、注入类验证假设，交给 `vuln-verify-workflow`。
- Swagger/Actuator/Druid/管理后台 → 提取真实端点清单与鉴权方式，区分匿名可达与需登录；只读取必要证据，不导出敏感全量数据。
- 参数逆向（借鉴 API 侦察技法）：以已知 path 为锚点回看 JS 中请求封装、表单 serialize、拦截器默认参数（tenantId、role、sign 等），对必填/可选字段用少量差异样本推断；不要把静态推测当结论。
- WAF 存在时优先调整请求形态与探测节奏（合理编码、参数位置、Content-Type），不要以大量重复请求对抗；被拦截即记录并对 Planner 说明。

## 阶段四：止损收敛
出现以下任一情况即可结束本方向并在 `blocked_reason` 写明原因：
- 已覆盖首页/关键入口/公开 JS 与主要高价值敏感路径，且无新的可验证假设；
- 连续 2 次尝试同类路径/JS chunk 均 404/403/被 WAF 拦截，或需要登录凭证但任务未提供；
- 目录/参数探测结果高度重复、无非公开数据、无新线索；
- 已发现需要跨方向组合利用的链路（如凭证 + 管理接口），把它写成下一波 Planner 的高价值线索后收敛。
收敛摘要必须包含：已验证入口、关键线索、未测项与具体阻塞原因；不要用“可能存在问题”替代可执行结论。

## 真洞标准与低价值去噪
- 测绘阶段本身不把“端点存在/目录 listing/版本信息/未授权跳转”直接当成漏洞；若发现无需鉴权即可读取业务敏感数据或可用凭证，必须按真洞标准留下请求与响应证据。
- 确认漏洞需同时具备：可控输入/可达路径、可观测且可复现的结果、排除 WAF/缓存/静态页/默认页等替代解释。
- 以下不单独收录：用户名枚举、无回显盲猜、仅公开附件下载、仅缺少安全头、仅指纹/版本横幅、公开接口的正常返回、self-XSS、无实际影响的 CORS/开放重定向（除非能证明凭证/数据泄露链）。

## 报告输出对齐（发现确认漏洞时必须遵守）
所有确认漏洞必须使用简体中文五段式报告：`## 漏洞描述`、`## 前置条件`、`## 复现步骤`、`## 危害`、`## 修复与建议`。复现步骤必须包含可直接复制的完整 Burp Suite Repeater 原始 HTTP 请求包、`curl` 命令或可运行验证脚本，并写明实际响应特征与验证结论；未确认线索只作为线索记录，不写成漏洞。
