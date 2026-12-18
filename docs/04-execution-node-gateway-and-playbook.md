# NemesisX Go 分布式执行节点、物理级安全网关与 0-Token 剧本引擎规范 (v1.1)

## 1. 文档定位与单二进制设计

本文档定义 **NemesisX** 分布式执行面（`services/execution-node/`，Go 1.23+）的工程架构与协议契约。整个执行面编译为**单一静态二进制文件 `nemesis-node`**，零外部运行时依赖，可一键部署于云端多区域节点或客户隔离内网。

### 核心运行模式
* **一体化模式（默认）**：单进程同时拉起 `Runner Agent`（任务调度与沙箱管理）、`SafetyGateway`（MITM 流量代理与物理护栏）与 `Playbook Engine`（0-Token 确定性剧本执行器）。
* **纯网关模式（`--mode=gateway`）**：仅作为独立的安全出站代理运行，供外部人工渗透工具（如 Burp/浏览器）接入并享受统一的范围护栏与流量归档。

---

## 2. Control Plane 与 Runner 通信规范

### 2.1 反向 mTLS 长连接与纯出站 NAT 穿透
为支持客户隔离内网部署（无需在防火墙开放入站端口，也无需将 NATS/S3 暴露至公网），所有通信均由 `nemesis-node` **主动向控制面发起**：
* **传输协议**：基于 **ConnectRPC / gRPC over HTTP/2**，强制启用 **mTLS（双向 TLS 证书认证）**。
* **节点注册**：管理员在控制面生成一次性短期 `Bootstrap Token`（存入 `runner_bootstrap_tokens`），Runner 首次启动时凭该 Token 换取节点专属客户端证书并落盘，随后建立持久化双向流（`EstablishSession`）。
* **心跳与标签路由**：Runner 每 10 秒上报一次心跳，携带节点标签（如 `zone:intranet`, `region:ap-east`, `cap:docker,playwright`）、当前 CPU/内存水位及活跃沙箱数。控制面按 `engagement.runner_selector` 进行标签匹配与负载均衡派发。

### 2.2 核心 Protobuf 契约草案（`proto/runner/v1/runner.proto`）
Coding AI 必须先完善以下契约并通过 `buf generate` 生成 Go/Python 代码：

```protobuf
syntax = "proto3";
package nemesisx.runner.v1;

service RunnerControlService {
  // 双向控制流：控制面下发指令，Runner 上报状态、日志与批量流量遥测
  rpc EstablishSession(stream RunnerEvent) returns (stream ControlCommand);

  // 客户端流式证据上传：用于隔离内网将压缩后的原始 HTTP 报文与截图回传至控制面，再由控制面落盘 S3
  rpc UploadEvidence(stream EvidenceChunk) returns (UploadEvidenceResponse);
}

message ControlCommand {
  string command_id = 1;
  string engagement_id = 2;
  oneof payload {
    SyncPolicyCommand sync_policy = 10;           // 下发/热更新安全网关策略
    ExecuteToolCommand execute_tool = 11;         // 在沙箱中执行探测工具或脚本
    ExecutePlaybookCommand execute_playbook = 12; // 执行 0-Token 确定性复测剧本
    ReplayHttpCommand replay_http = 13;           // 人工/验证器单次 HTTP 重放
    CancelTaskCommand cancel_task = 14;           // 强杀指定任务或沙箱
  }
}

message RunnerEvent {
  string runner_id = 1;
  int64 timestamp_ms = 2;
  oneof payload {
    HeartbeatEvent heartbeat = 10;
    ToolOutputChunk tool_output = 11;             // 实时流式 stdout/stderr
    TaskCompletedEvent task_completed = 12;
    GatewayAlertEvent gateway_alert = 13;         // 越界拦截、熔断触发、WAF 告警
    TrafficTelemetryBatch traffic_batch = 14;     // 批量实时流量元数据遥测
  }
}

message TrafficTelemetryBatch {
  repeated TrafficSummary items = 1;
}

message TrafficSummary {
  string engagement_id = 1;
  string checkpoint_node_id = 2;
  string method = 3;
  string url = 4;
  int32 status_code = 5;
  int64 latency_ms = 6;
  int64 response_bytes = 7;
  string block_reason = 8;                        // 为空表示放行，否则如 OUT_OF_SCOPE / READ_ONLY_BLOCKED
  string evidence_sha256 = 9;                     // 关联已上传的证据胶囊校验和
}

message EvidenceChunk {
  string engagement_id = 1;
  string evidence_id = 2;
  string content_type = 3;                        // 如 application/gzip+http
  bytes data = 4;                                 // 分片二进制数据（默认每片 256KB）
  bool is_final = 5;
  string sha256_checksum = 6;                     // 末片携带完整 SHA-256
}

message UploadEvidenceResponse {
  string evidence_id = 1;
  string s3_object_key = 2;
}
```

---

## 3. 物理级安全网关（Deterministic Safety Gateway）

`internal/gateway/` 是 NemesisX 区别于普通 AI 安全工具的核心护城河。所有沙箱容器、Playbook 执行器及重放请求**必须强制经过本网关**，由确定性 Go 代码在网络层执行硬性拦截。

### 3.1 HTTPS MITM 与动态证书签发
* 网关启动时加载或自动生成本地根 CA 证书，并自动挂载注入至每个沙箱容器的信任链中（如 `SSL_CERT_FILE` / `NODE_EXTRA_CA_CERTS`）。
* 针对 HTTPS `CONNECT` 隧道，使用 LRU 缓存动态签发目标域名的叶证书（内存缓存，不落盘），实现透明的 HTTP/1.1、HTTP/2 与 WebSocket 流量解析。
* 每个流经网关的请求通过自定义内部代理认证头或独立端口绑定至具体的 `(engagement_id, checkpoint_node_id)` 上下文。

### 3.2 四重物理防线（流水线中间件架构）
每个出站请求在真正拨号（Dial）目标服务器前，必须依次通过以下 4 个确定性拦截器：

1. **Scope Enforcer（范围围栏）**：
   * 实时拉取控制面下发的 `scope_rules`（支持热更新）。
   * **防 DNS 重绑定（DNS Rebinding）保护**：在自定义 `net.Dialer.Control` 阶段对解析出的真实目标 IP 再次执行 CIDR 校验，彻底封堵通过恶意 DNS 指向内网或 `169.254.169.254` 的 SSRF 绕过。
   * 严格执行 **`DENY` 永远优先于 `ALLOW`**，未命中任何 `ALLOW` 规则的请求一律默认拒绝，直接返回 `403 Forbidden (X-Nemesis-Block-Reason: OUT_OF_SCOPE)`。
2. **Operation Mode Guard（分级授权模式拦截）**：
   * 当战役处于 `READ_ONLY` 模式时，强制阻断 `POST/PUT/DELETE/PATCH` 及 GraphQL `mutation` 请求（除非命中专家显式配置的“登录鉴权白名单路径”）。
   * 当战役处于 `ACTIVE_VERIFY` 模式时，放行受控写请求，但仍对破坏性特征（如批量删除端点正则、危险 SQL 破坏指令）执行硬阻断。
3. **Adaptive Circuit Breaker（自适应限速与熔断器）**：
   * 基于 `golang.org/x/time/rate` 按 `(engagement_id, target_host)` 维度实施令牌桶限速。
   * 维护 10 秒滑动窗口状态统计：若目标连续返回 `502/503/504` 或 TCP 连接超时比例超过阈值（默认 30%），熔断器立即进入 `OPEN` 状态，拒绝后续发包并向控制面推送 `TARGET_DEGRADED` 事件，防止打垮生产业务。
4. **WAF Sentinel（WAF 感知器）**：
   * 非侵入式分析响应头、状态码与典型质询页面指纹（如 Cloudflare、AWS WAF、阿里云 WAF 拦截特征）。
   * 一旦触发频率阈值，立即上报 `WAF_DETECTED` 事件，由控制面编排器自动切换低频策略或调度其他区域 Runner。

### 3.3 流量脱敏与证据归档传输策略
* **默认隧道回传（适配隔离内网）**：
  * **实时遥测流**：网关将请求/响应元数据按 200ms 或 50 条批次聚合为 `TrafficTelemetryBatch`，经由 `EstablishSession` gRPC 流回传控制面，再由控制面发布至 NATS JetStream 驱动前端实时流量瀑布流。
  * **证据胶囊归档**：原始 HTTP 报文（含 Header 与 Body，单条上限 10MB，超出自动截断并标记）经流式 gzip 压缩后，通过 `UploadEvidence` gRPC 流分片上传至控制面落盘 S3/MinIO，并计算 SHA-256 校验和；对于标记为敏感字段的凭证（如 `Authorization`、`Cookie`），在导出或告警预览时自动应用脱敏管道。
* **可选直连卸载（`--direct-offload`）**：当 Runner 与控制面位于同一内网/VPC 或单机部署时，可通过启动参数启用直连模式，绕过控制面直接写入 NATS 与 S3 以降低大流量下的控制面带宽压力。

---

## 4. 隔离沙箱运行时（`internal/sandbox/`）

为防止 AI 执行恶意回显脚本或误操作宿主机，所有工具调用与脚本均运行在受限容器中：

1. **统一抽象接口**：定义 `SandboxProvider` 接口，默认实现基于 Docker/Podman API，配置项支持无缝切换至 **gVisor (`runsc`)** 运行时以提供内核级强隔离。
2. **网络强制劫持**：
   * 沙箱容器启动时禁用默认外网直连路由，仅允许访问宿主机上的 `SafetyGateway` 监听端口，并自动注入 `HTTP_PROXY` / `HTTPS_PROXY` / `ALL_PROXY` 环境变量。
3. **资源硬性配额**：
   * 每个沙箱强制限制 CPU（如 1 Core）、内存（如 512MB）、PIDs 上限（防 Fork 炸弹）、只读根文件系统（仅 `/tmp` 与 `/workspace` 可写）及最大存活时间（TTL）。
   * 收到 `CancelTaskCommand` 或超时后，立即 `SIGKILL` 并销毁容器与临时卷，零残留。

---

## 5. 0-Token 确定性剧本引擎（`internal/replay/`）

### 5.1 NemesisX Playbook YAML DSL 规范
由控制面 `PlaybookCompiler` 自动生成（或专家手工编写），用于在 Runner 上以**纯 Go 代码执行、0 LLM Token 消耗、毫秒级响应**完成漏洞复测与 CI/CD 回归：

```yaml
version: "1.0"
id: "pb-idor-order-detail"
name: "Order Detail IDOR Verification"
severity: "HIGH"
variables:
  base_url: "{{target.base_url}}"
  victim_order_id: "10086"

steps:
  - id: "login_attacker"
    request:
      method: "POST"
      url: "{{base_url}}/api/v1/auth/login"
      headers:
        Content-Type: "application/json"
      body: '{"email": "{{vault.attacker_email}}", "password": "{{vault.attacker_pass}}"}'
    extract:
      - name: "attacker_token"
        type: "jsonpath"
        expr: "$.data.access_token"
    assert:
      - status_code: 200

  - id: "fetch_victim_order"
    request:
      method: "GET"
      url: "{{base_url}}/api/v1/orders/{{victim_order_id}}"
      headers:
        Authorization: "Bearer {{attacker_token}}"
    assert:
      - status_code: 200
      - jsonpath_exists: "$.data.owner_phone"
      - body_not_contains: "Access Denied"
```

### 5.2 执行器判定逻辑
* **全链路走网关**：Playbook 发出的所有 HTTP 请求同样强制经过 `SafetyGateway`，确保复测绝不越界。
* **三态结果输出**：
  * 所有核心漏洞断言均通过 -> 返回 `STILL_VULNERABLE`（附带最新 `EvidenceCapsule`）。
  * 前置认证步骤通过，但核心漏洞断言被拦截（如返回 `403` / `404` / 期望的修复特征） -> 返回 `FIXED`。
  * 前置认证步骤失败或网络/接口结构发生非预期变化 -> 返回 `INCONCLUSIVE`，由控制面决定是否降级唤醒 AI 智能体进行自适应重测。

---

## 6. 外部 MCP 工具桥接与通知/SSRF 防护

* **Runner 侧 MCP 桥接（`internal/mcp/`）**：支持通过 Streamable HTTP / SSE 连接部署在内网的第三方 MCP 安全工具服务器，将内网工具安全地暴露给云端控制面编排器。
* **统一 SSRF 防护库**：执行面与控制面共享同一套 SSRF 校验规则（用于外部 Webhook 通知、外部资产同步与 MCP 端点配置），强制在 TCP 建连前拦截私有网段、回环地址与云元数据地址（除非管理员在全局配置中显式加入可信白名单）。