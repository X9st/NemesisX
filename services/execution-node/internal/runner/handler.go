package runner

import (
	"bufio"
	"bytes"
	"context"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"net/url"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	runnerv1 "github.com/X9st/NemesisX/services/execution-node/gen/runner/v1"
	"github.com/X9st/NemesisX/services/execution-node/internal/gateway"
	"github.com/X9st/NemesisX/services/execution-node/internal/replay"
	"github.com/X9st/NemesisX/services/execution-node/internal/sandbox"
)

const (
	defaultPlaybookTimeout = 120 * time.Second
	defaultToolTimeout     = 120 * time.Second
	defaultReplayTimeout   = 30 * time.Second
	maxReplayResponseBytes = 2 << 20
)

// LocalHandlerConfig wires the handler to the gateway, replay engine, sandbox
// provider and the outbound gateway proxy used for manual replay.
type LocalHandlerConfig struct {
	Gateway         *gateway.Gateway
	Executor        *replay.Executor
	Sandbox         sandbox.SandboxProvider
	SandboxImage    string
	SandboxProxyURL string // proxy URL reachable from inside sandbox containers
	SandboxCAPath   string // host path of the gateway CA mounted into sandboxes
	ProxyURL        string // gateway proxy URL reachable from this process
	GatewayCAPEM    []byte
	Logger          *slog.Logger
}

// LocalHandler executes control commands locally and also acts as the gateway
// Sink, forwarding telemetry/alerts/evidence to the control plane.
type LocalHandler struct {
	gateway         *gateway.Gateway
	executor        *replay.Executor
	sandbox         sandbox.SandboxProvider
	sandboxImage    string
	sandboxProxyURL string
	sandboxCAPath   string
	gatewayCAPEM    string
	replayClient    *http.Client
	logger          *slog.Logger

	mu      sync.RWMutex
	session *Session
	tasks   map[string]context.CancelFunc
	seq     atomic.Int64
}

// NewLocalHandler builds the command handler and replay HTTP client.
func NewLocalHandler(cfg LocalHandlerConfig) (*LocalHandler, error) {
	if cfg.Gateway == nil {
		return nil, errors.New("local handler requires a gateway")
	}
	if cfg.Executor == nil {
		return nil, errors.New("local handler requires a replay executor")
	}
	if cfg.ProxyURL == "" {
		return nil, errors.New("local handler requires the gateway proxy URL")
	}
	proxyURL, err := url.Parse(cfg.ProxyURL)
	if err != nil {
		return nil, fmt.Errorf("parse gateway proxy URL: %w", err)
	}
	roots := x509.NewCertPool()
	if len(cfg.GatewayCAPEM) > 0 && !roots.AppendCertsFromPEM(cfg.GatewayCAPEM) {
		return nil, errors.New("invalid gateway CA PEM for local handler")
	}
	client := &http.Client{
		Transport: &http.Transport{
			Proxy:             http.ProxyURL(proxyURL),
			TLSClientConfig:   &tls.Config{RootCAs: roots, MinVersion: tls.VersionTLS12},
			ForceAttemptHTTP2: false,
			MaxIdleConns:      8,
			IdleConnTimeout:   30 * time.Second,
			GetProxyConnectHeader: func(ctx context.Context, _ *url.URL, _ string) (http.Header, error) {
				return gateway.ProxyConnectHeader(ctx), nil
			},
		},
	}
	logger := cfg.Logger
	if logger == nil {
		logger = slog.Default()
	}
	image := cfg.SandboxImage
	if image == "" {
		image = sandbox.DefaultImage
	}
	return &LocalHandler{
		gateway:         cfg.Gateway,
		executor:        cfg.Executor,
		sandbox:         cfg.Sandbox,
		sandboxImage:    image,
		sandboxProxyURL: cfg.SandboxProxyURL,
		sandboxCAPath:   cfg.SandboxCAPath,
		gatewayCAPEM:    string(cfg.GatewayCAPEM),
		replayClient:    client,
		logger:          logger,
		tasks:           make(map[string]context.CancelFunc),
	}, nil
}

// OnSessionChanged implements Handler; the gateway sink follows the session.
func (h *LocalHandler) OnSessionChanged(session *Session) {
	h.mu.Lock()
	h.session = session
	h.mu.Unlock()
}

func (h *LocalHandler) currentSession() *Session {
	h.mu.RLock()
	defer h.mu.RUnlock()
	return h.session
}

func (h *LocalHandler) emit(event *runnerv1.RunnerEvent) error {
	session := h.currentSession()
	if session == nil {
		return errors.New("no active control session")
	}
	return session.SendEvent(event)
}

// OnTraffic implements gateway.Sink: batches traffic telemetry over gRPC.
func (h *LocalHandler) OnTraffic(records []gateway.TrafficRecord) {
	if len(records) == 0 {
		return
	}
	items := make([]*runnerv1.TrafficSummary, 0, len(records))
	for _, record := range records {
		items = append(items, &runnerv1.TrafficSummary{
			EngagementId:     record.EngagementID,
			CheckpointNodeId: record.CheckpointNodeID,
			Method:           record.Method,
			Url:              record.URL,
			StatusCode:       int32(record.StatusCode),
			LatencyMs:        record.LatencyMs,
			ResponseBytes:    record.ResponseBytes,
			BlockReason:      record.BlockReason,
			EvidenceSha256:   record.EvidenceSHA256,
		})
	}
	if err := h.emit(&runnerv1.RunnerEvent{
		Payload: &runnerv1.RunnerEvent_TrafficBatch{
			TrafficBatch: &runnerv1.TrafficTelemetryBatch{Items: items},
		},
	}); err != nil {
		h.logger.Warn("send traffic batch failed", "error", err)
	}
}

// OnAlert implements gateway.Sink: forwards circuit breaker / WAF alerts.
func (h *LocalHandler) OnAlert(alert gateway.GatewayAlert) {
	alertType := runnerv1.GatewayAlertType_GATEWAY_ALERT_TYPE_UNSPECIFIED
	switch alert.Type {
	case gateway.AlertTargetDegraded:
		alertType = runnerv1.GatewayAlertType_GATEWAY_ALERT_TYPE_TARGET_DEGRADED
	case gateway.AlertWAFDetected:
		alertType = runnerv1.GatewayAlertType_GATEWAY_ALERT_TYPE_WAF_DETECTED
	}
	event := &runnerv1.GatewayAlertEvent{
		AlertType:        alertType,
		EngagementId:     alert.EngagementID,
		Host:             alert.Host,
		Detail:           alert.Detail,
		MetricValue:      alert.MetricValue,
		CheckpointNodeId: alert.CheckpointNodeID,
		TimestampMs:      alert.Timestamp.UnixMilli(),
	}
	if err := h.emit(&runnerv1.RunnerEvent{
		Payload: &runnerv1.RunnerEvent_GatewayAlert{GatewayAlert: event},
	}); err != nil {
		h.logger.Warn("send gateway alert failed", "error", err)
	}
}

// OnEvidence implements gateway.Sink: streams evidence via UploadEvidence.
func (h *LocalHandler) OnEvidence(capsule gateway.EvidenceCapsule) error {
	session := h.currentSession()
	if session == nil {
		return errors.New("no active control session for evidence upload")
	}
	uploadCtx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	_, err := session.UploadEvidence(uploadCtx, capsule)
	return err
}

// HandleCommand implements Handler and dispatches ControlCommand payloads.
func (h *LocalHandler) HandleCommand(ctx context.Context, session *Session, cmd *runnerv1.ControlCommand) {
	if cmd == nil {
		return
	}
	switch payload := cmd.Payload.(type) {
	case *runnerv1.ControlCommand_SyncPolicy:
		if payload.SyncPolicy == nil {
			return
		}
		policy := gatewayPolicyFromProto(payload.SyncPolicy)
		if err := h.gateway.SyncPolicy(policy); err != nil {
			h.logger.Warn("sync policy failed", "error", err)
			return
		}
		h.logger.Info("gateway policy synced",
			"engagement_id", policy.EngagementID,
			"version", policy.PolicyVersion,
			"mode", policy.OperationMode,
			"rules", len(policy.ScopeRules),
		)
	case *runnerv1.ControlCommand_ExecutePlaybook:
		if payload.ExecutePlaybook != nil {
			go h.runPlaybook(ctx, cmd.GetEngagementId(), payload.ExecutePlaybook)
		}
	case *runnerv1.ControlCommand_ExecuteTool:
		if payload.ExecuteTool != nil {
			go h.runTool(ctx, cmd.GetEngagementId(), payload.ExecuteTool)
		}
	case *runnerv1.ControlCommand_ReplayHttp:
		if payload.ReplayHttp != nil {
			go h.runReplayHTTP(ctx, cmd.GetEngagementId(), payload.ReplayHttp)
		}
	case *runnerv1.ControlCommand_CancelTask:
		if payload.CancelTask != nil {
			taskID := payload.CancelTask.GetTaskId()
			h.cancelTask(taskID)
			if h.sandbox != nil {
				go func() {
					cancelCtx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
					defer cancel()
					_ = h.sandbox.Cancel(cancelCtx, taskID)
				}()
			}
		}
	}
	_ = session
}

func (h *LocalHandler) registerTask(parent context.Context, taskID string, timeout time.Duration) (context.Context, func()) {
	ctx, cancel := context.WithTimeout(parent, timeout)
	h.mu.Lock()
	if previous, exists := h.tasks[taskID]; exists {
		previous()
	}
	h.tasks[taskID] = cancel
	h.mu.Unlock()
	return ctx, func() {
		cancel()
		h.mu.Lock()
		delete(h.tasks, taskID)
		h.mu.Unlock()
	}
}

func (h *LocalHandler) cancelTask(taskID string) bool {
	h.mu.RLock()
	cancel, ok := h.tasks[taskID]
	h.mu.RUnlock()
	if ok {
		cancel()
	}
	return ok
}

func (h *LocalHandler) nextTaskID(prefix string) string {
	return fmt.Sprintf("%s-%d", prefix, h.seq.Add(1))
}

func (h *LocalHandler) sendTaskCompleted(taskID string, status runnerv1.TaskStatus, exitCode int32, resultJSON, errorMessage string, duration time.Duration) {
	event := &runnerv1.TaskCompletedEvent{
		TaskId:       taskID,
		Status:       status,
		ExitCode:     exitCode,
		ResultJson:   resultJSON,
		ErrorMessage: errorMessage,
		DurationMs:   duration.Milliseconds(),
	}
	if err := h.emit(&runnerv1.RunnerEvent{
		Payload: &runnerv1.RunnerEvent_TaskCompleted{TaskCompleted: event},
	}); err != nil {
		h.logger.Warn("send task completed failed", "task_id", taskID, "error", err)
	}
}

func (h *LocalHandler) runPlaybook(ctx context.Context, engagementID string, cmd *runnerv1.ExecutePlaybookCommand) {
	start := time.Now()
	taskID := cmd.GetTaskId()
	if taskID == "" {
		taskID = h.nextTaskID("playbook")
	}
	taskCtx, done := h.registerTask(ctx, taskID, secondsOrDefault(cmd.GetTimeoutSeconds(), defaultPlaybookTimeout))
	defer done()

	target := map[string]string{}
	vault := map[string]string{}
	for key, value := range cmd.GetVariables() {
		switch {
		case strings.HasPrefix(key, "target."):
			target[strings.TrimPrefix(key, "target.")] = value
		case strings.HasPrefix(key, "vault."):
			vault[strings.TrimPrefix(key, "vault.")] = value
		default:
			target[key] = value
			vault[key] = value
		}
	}
	input := replay.Input{
		Target:           target,
		Vault:            vault,
		EngagementID:     engagementID,
		CheckpointNodeID: cmd.GetCheckpointNodeId(),
	}
	result, err := h.executor.Run(taskCtx, cmd.GetPlaybookYaml(), input)
	if err != nil {
		h.sendTaskCompleted(taskID, runnerv1.TaskStatus_TASK_STATUS_FAILED, -1, "", err.Error(), time.Since(start))
		return
	}
	steps := make([]map[string]any, 0, len(result.Steps))
	for _, step := range result.Steps {
		steps = append(steps, map[string]any{
			"step_id":      step.StepID,
			"status_code":  step.StatusCode,
			"passed":       step.Passed,
			"block_reason": step.BlockReason,
			"error":        step.Error,
			"extracted":    step.Extracted,
		})
	}
	encoded, _ := json.Marshal(map[string]any{
		"verdict":     result.Verdict,
		"reason":      result.Reason,
		"playbook_id": cmd.GetPlaybookId(),
		"steps":       steps,
	})
	h.sendTaskCompleted(taskID, runnerv1.TaskStatus_TASK_STATUS_SUCCEEDED, 0, string(encoded), "", time.Since(start))
}

func (h *LocalHandler) runTool(ctx context.Context, engagementID string, cmd *runnerv1.ExecuteToolCommand) {
	start := time.Now()
	taskID := cmd.GetTaskId()
	if taskID == "" {
		taskID = h.nextTaskID("tool")
	}
	taskCtx, done := h.registerTask(ctx, taskID, secondsOrDefault(cmd.GetTimeoutSeconds(), defaultToolTimeout))
	defer done()

	if h.sandbox == nil {
		h.sendTaskCompleted(taskID, runnerv1.TaskStatus_TASK_STATUS_FAILED, -1, "", "no sandbox provider configured", time.Since(start))
		return
	}
	args, err := parseToolArguments(cmd.GetArgumentsJson())
	if err != nil {
		h.sendTaskCompleted(taskID, runnerv1.TaskStatus_TASK_STATUS_FAILED, -1, "", err.Error(), time.Since(start))
		return
	}
	command := append([]string{cmd.GetToolName()}, args...)
	extraEnv := map[string]string{}
	if trimmed := strings.TrimSpace(engagementID); trimmed != "" {
		extraEnv["NEMESIS_ENGAGEMENT_ID"] = trimmed
	}
	spec := sandbox.SandboxSpec{
		TaskID:          taskID,
		Image:           h.sandboxImage,
		Command:         command,
		GatewayProxyURL: proxyURLWithEngagement(h.sandboxProxyURL, engagementID),
		CACertHostPath:  h.sandboxCAPath,
		CACertPEM:       h.gatewayCAPEM,
		ExtraEnv:        extraEnv,
		TTL:             secondsOrDefault(cmd.GetTimeoutSeconds(), defaultToolTimeout),
	}
	result, runErr := h.sandbox.Run(taskCtx, spec, func(stream string, text string) {
		chunk := &runnerv1.ToolOutputChunk{
			TaskId: taskID,
			Stream: stream,
			Text:   text,
			Seq:    h.seq.Add(1),
		}
		if err := h.emit(&runnerv1.RunnerEvent{
			Payload: &runnerv1.RunnerEvent_ToolOutput{ToolOutput: chunk},
		}); err != nil {
			h.logger.Debug("send tool output failed", "error", err)
		}
	})

	if runErr != nil {
		h.sendTaskCompleted(taskID, runnerv1.TaskStatus_TASK_STATUS_FAILED, -1, "", runErr.Error(), time.Since(start))
		return
	}
	status := runnerv1.TaskStatus_TASK_STATUS_SUCCEEDED
	exitCode := int32(result.ExitCode)
	switch {
	case result.Canceled:
		status = runnerv1.TaskStatus_TASK_STATUS_CANCELLED
	case result.TimedOut:
		status = runnerv1.TaskStatus_TASK_STATUS_TIMED_OUT
	case result.ExitCode != 0:
		status = runnerv1.TaskStatus_TASK_STATUS_FAILED
	}
	stdout := result.Stdout
	stderr := result.Stderr
	const maxToolOutputChars = 6000
	if len(stdout) > maxToolOutputChars {
		stdout = stdout[:maxToolOutputChars] + "\n...(truncated)"
	}
	if len(stderr) > maxToolOutputChars {
		stderr = stderr[:maxToolOutputChars] + "\n...(truncated)"
	}
	encoded, _ := json.Marshal(map[string]any{
		"exit_code": exitCode,
		"timed_out": result.TimedOut,
		"canceled":  result.Canceled,
		"stdout":    stdout,
		"stderr":    stderr,
	})
	h.sendTaskCompleted(taskID, status, exitCode, string(encoded), "", time.Since(start))
}

func (h *LocalHandler) runReplayHTTP(ctx context.Context, engagementID string, cmd *runnerv1.ReplayHttpCommand) {
	start := time.Now()
	taskID := cmd.GetTaskId()
	if taskID == "" {
		taskID = h.nextTaskID("replay")
	}
	replayID := cmd.GetReplayId()
	if replayID == "" {
		replayID = taskID
	}
	taskCtx, done := h.registerTask(ctx, taskID, secondsOrDefault(cmd.GetTimeoutSeconds(), defaultReplayTimeout))
	defer done()

	emitResult := func(statusCode int, headers map[string]string, body []byte, blockReason string) {
		event := &runnerv1.ReplayResultEvent{
			ReplayId:         replayID,
			TaskId:           taskID,
			EngagementId:     engagementID,
			CheckpointNodeId: cmd.GetCheckpointNodeId(),
			StatusCode:       int32(statusCode),
			Headers:          headers,
			Body:             body,
			Blocked:          blockReason != "",
			BlockReason:      blockReason,
			DurationMs:       time.Since(start).Milliseconds(),
		}
		if err := h.emit(&runnerv1.RunnerEvent{
			Payload: &runnerv1.RunnerEvent_ReplayResult{ReplayResult: event},
		}); err != nil {
			h.logger.Warn("send replay result failed", "replay_id", replayID, "error", err)
		}
	}

	taskCtx = gateway.WithEngagementID(taskCtx, engagementID)
	req, err := http.ReadRequest(bufio.NewReader(bytes.NewReader(cmd.GetRawRequest())))
	if err != nil {
		h.logger.Warn("parse replay http request failed", "error", err)
		emitResult(0, nil, nil, "")
		return
	}
	targetURL, err := url.Parse(cmd.GetTargetUrl())
	if err != nil || targetURL.Scheme == "" || targetURL.Host == "" {
		h.logger.Warn("invalid replay target_url", "target_url", cmd.GetTargetUrl())
		emitResult(0, nil, nil, "")
		return
	}
	req.URL.Scheme = targetURL.Scheme
	req.URL.Host = targetURL.Host
	req.Host = targetURL.Host
	req.RequestURI = ""
	if req.Body == nil {
		req.Body = http.NoBody
	}
	if engagementID != "" {
		req.Header.Set("X-Nemesis-Engagement-Id", engagementID)
	}
	if cmd.GetCheckpointNodeId() != "" {
		req.Header.Set("X-Nemesis-Checkpoint-Id", cmd.GetCheckpointNodeId())
	}

	resp, err := h.replayClient.Do(req.WithContext(taskCtx))
	if err != nil {
		h.logger.Warn("replay http request failed", "error", err)
		emitResult(0, nil, []byte("SafetyGateway request failed: "+err.Error()), "")
		return
	}
	defer func() { _ = resp.Body.Close() }()
	body, _ := io.ReadAll(io.LimitReader(resp.Body, maxReplayResponseBytes))
	headers := make(map[string]string, len(resp.Header))
	for key, values := range resp.Header {
		headers[key] = strings.Join(values, ", ")
	}
	emitResult(resp.StatusCode, headers, body, resp.Header.Get("X-Nemesis-Block-Reason"))
}

func parseToolArguments(raw string) ([]string, error) {
	trimmed := strings.TrimSpace(raw)
	if trimmed == "" || trimmed == "null" {
		return nil, nil
	}
	if strings.HasPrefix(trimmed, "[") {
		var args []string
		if err := json.Unmarshal([]byte(trimmed), &args); err != nil {
			return nil, fmt.Errorf("arguments_json must be a string array or {\"args\": [...]}: %w", err)
		}
		return args, nil
	}
	if strings.HasPrefix(trimmed, "{") {
		var envelope struct {
			Args *[]string `json:"args"`
		}
		if err := json.Unmarshal([]byte(trimmed), &envelope); err != nil {
			return nil, fmt.Errorf("arguments_json must be a string array or {\"args\": [...]}: %w", err)
		}
		if envelope.Args == nil {
			return nil, errors.New(
				`arguments_json object must contain {"args": [...]} (e.g. {"args": ["-sS", "https://example.com"]}); ` +
					`{"command": "..."} shell strings are not accepted`,
			)
		}
		return *envelope.Args, nil
	}
	return nil, errors.New("arguments_json must be a JSON array or object")
}

func secondsOrDefault(seconds int32, fallback time.Duration) time.Duration {
	if seconds <= 0 {
		return fallback
	}
	return time.Duration(seconds) * time.Second
}

// gatewayPolicyFromProto converts the SyncPolicyCommand protobuf into the
// gateway's internal policy snapshot.
func gatewayPolicyFromProto(cmd *runnerv1.SyncPolicyCommand) gateway.Policy {
	policy := gateway.Policy{
		EngagementID:  cmd.GetEngagementId(),
		PolicyVersion: cmd.GetPolicyVersion(),
	}
	switch cmd.GetOperationMode() {
	case runnerv1.OperationMode_OPERATION_MODE_ACTIVE_VERIFY:
		policy.OperationMode = gateway.ModeActiveVerify
	case runnerv1.OperationMode_OPERATION_MODE_READ_ONLY:
		policy.OperationMode = gateway.ModeReadOnly
	default:
		policy.OperationMode = gateway.ModeReadOnly
	}
	for _, rule := range cmd.GetScopeRules() {
		converted := gateway.ScopeRule{
			RuleID:   rule.GetRuleId(),
			Pattern:  rule.GetPattern(),
			Priority: int(rule.GetPriority()),
		}
		switch rule.GetEffect() {
		case runnerv1.ScopeRuleEffect_SCOPE_RULE_EFFECT_ALLOW:
			converted.Effect = gateway.EffectAllow
		case runnerv1.ScopeRuleEffect_SCOPE_RULE_EFFECT_DENY:
			converted.Effect = gateway.EffectDeny
		}
		switch rule.GetMatchType() {
		case runnerv1.ScopeMatchType_SCOPE_MATCH_TYPE_CIDR:
			converted.MatchType = gateway.MatchCIDR
		case runnerv1.ScopeMatchType_SCOPE_MATCH_TYPE_DOMAIN_WILDCARD:
			converted.MatchType = gateway.MatchDomainWildcard
		case runnerv1.ScopeMatchType_SCOPE_MATCH_TYPE_URL_REGEX:
			converted.MatchType = gateway.MatchURLRegex
		case runnerv1.ScopeMatchType_SCOPE_MATCH_TYPE_PORT_RANGE:
			converted.MatchType = gateway.MatchPortRange
		}
		policy.ScopeRules = append(policy.ScopeRules, converted)
	}
	if safety := cmd.GetSafetyPolicy(); safety != nil {
		policy.SafetyPolicy = gateway.SafetyPolicy{
			MaxQPS:                    safety.GetMaxQps(),
			BreakerErrorRateThreshold: safety.GetBreakerErrorRateThreshold(),
			BreakerWindowSeconds:      int(safety.GetBreakerWindowSeconds()),
			AllowedHTTPMethods:        safety.GetAllowedHttpMethods(),
			ReadOnlyAllowlistPaths:    safety.GetReadOnlyAllowlistPaths(),
			BlockedRequestPatterns:    safety.GetBlockedRequestPatterns(),
			MaxEvidenceBodyBytes:      int64(safety.GetMaxEvidenceBodyBytes()),
		}
	}
	return policy
}
