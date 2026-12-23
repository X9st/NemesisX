package runner

import (
	"context"
	"encoding/json"
	"log/slog"
	"strings"
	"sync"
	"testing"
	"time"

	runnerv1 "github.com/X9st/NemesisX/services/execution-node/gen/runner/v1"
	"github.com/X9st/NemesisX/services/execution-node/internal/sandbox"
)

type fakeSandbox struct {
	mu      sync.Mutex
	spec    sandbox.SandboxSpec
	cancels []string
	result  *sandbox.RunResult
	runErr  error
	onRun   func(ctx context.Context, onOutput sandbox.OutputHandler)
}

func (f *fakeSandbox) Run(ctx context.Context, spec sandbox.SandboxSpec, onOutput sandbox.OutputHandler) (*sandbox.RunResult, error) {
	f.mu.Lock()
	f.spec = spec
	onRun := f.onRun
	f.mu.Unlock()
	if onRun != nil {
		onRun(ctx, onOutput)
	}
	if f.result != nil {
		return f.result, f.runErr
	}
	return &sandbox.RunResult{TaskID: spec.TaskID}, f.runErr
}

func (f *fakeSandbox) Cancel(_ context.Context, taskID string) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.cancels = append(f.cancels, taskID)
	return nil
}

func (f *fakeSandbox) Name() string { return "fake" }

func newTestSession() *Session {
	ctx, cancel := context.WithCancel(context.Background())
	return &Session{
		RunnerID: "runner-test",
		ctx:      ctx,
		cancel:   cancel,
		sendCh:   make(chan *runnerv1.RunnerEvent, 64),
		done:     make(chan struct{}),
	}
}

func drainEvents(session *Session) []*runnerv1.RunnerEvent {
	var events []*runnerv1.RunnerEvent
	for {
		select {
		case event := <-session.sendCh:
			events = append(events, event)
		default:
			return events
		}
	}
}

func TestGatewayPolicyFromProtoMapping(t *testing.T) {
	policy := gatewayPolicyFromProto(&runnerv1.SyncPolicyCommand{
		EngagementId:  "eng-42",
		OperationMode: runnerv1.OperationMode_OPERATION_MODE_ACTIVE_VERIFY,
		ScopeRules: []*runnerv1.ScopeRule{
			{RuleId: "allow", Effect: runnerv1.ScopeRuleEffect_SCOPE_RULE_EFFECT_ALLOW, MatchType: runnerv1.ScopeMatchType_SCOPE_MATCH_TYPE_CIDR, Pattern: "10.0.0.0/8", Priority: 5},
			{RuleId: "deny", Effect: runnerv1.ScopeRuleEffect_SCOPE_RULE_EFFECT_DENY, MatchType: runnerv1.ScopeMatchType_SCOPE_MATCH_TYPE_URL_REGEX, Pattern: `.*/admin.*`},
			{RuleId: "domains", Effect: runnerv1.ScopeRuleEffect_SCOPE_RULE_EFFECT_ALLOW, MatchType: runnerv1.ScopeMatchType_SCOPE_MATCH_TYPE_DOMAIN_WILDCARD, Pattern: "*.example.com"},
			{RuleId: "ports", Effect: runnerv1.ScopeRuleEffect_SCOPE_RULE_EFFECT_ALLOW, MatchType: runnerv1.ScopeMatchType_SCOPE_MATCH_TYPE_PORT_RANGE, Pattern: "443"},
		},
		SafetyPolicy: &runnerv1.SafetyPolicy{
			MaxQps:                    12,
			BreakerErrorRateThreshold: 0.25,
			BreakerWindowSeconds:      10,
			AllowedHttpMethods:        []string{"GET", "POST"},
			ReadOnlyAllowlistPaths:    []string{"/api/v1/auth/login"},
			BlockedRequestPatterns:    []string{`(?i)drop\s+table`},
			MaxEvidenceBodyBytes:      12345,
		},
		PolicyVersion: 7,
	})

	if policy.EngagementID != "eng-42" || policy.OperationMode != "ACTIVE_VERIFY" || policy.PolicyVersion != 7 {
		t.Fatalf("unexpected policy header: %+v", policy)
	}
	if len(policy.ScopeRules) != 4 {
		t.Fatalf("scope rules = %d, want 4", len(policy.ScopeRules))
	}
	if r := policy.ScopeRules[0]; r.Effect != "ALLOW" || r.MatchType != "CIDR" || r.Pattern != "10.0.0.0/8" || r.Priority != 5 {
		t.Errorf("rule 0 mismatch: %+v", r)
	}
	if r := policy.ScopeRules[1]; r.Effect != "DENY" || r.MatchType != "URL_REGEX" {
		t.Errorf("rule 1 mismatch: %+v", r)
	}
	if r := policy.ScopeRules[2]; r.MatchType != "DOMAIN_WILDCARD" {
		t.Errorf("rule 2 mismatch: %+v", r)
	}
	if r := policy.ScopeRules[3]; r.MatchType != "PORT_RANGE" {
		t.Errorf("rule 3 mismatch: %+v", r)
	}
	sp := policy.SafetyPolicy
	if sp.MaxQPS != 12 || sp.BreakerErrorRateThreshold != 0.25 || sp.BreakerWindowSeconds != 10 ||
		sp.MaxEvidenceBodyBytes != 12345 || len(sp.AllowedHTTPMethods) != 2 ||
		len(sp.ReadOnlyAllowlistPaths) != 1 || len(sp.BlockedRequestPatterns) != 1 {
		t.Errorf("safety policy mismatch: %+v", sp)
	}

	defaulted := gatewayPolicyFromProto(&runnerv1.SyncPolicyCommand{
		EngagementId:  "eng-default",
		OperationMode: runnerv1.OperationMode_OPERATION_MODE_READ_ONLY,
	})
	if defaulted.OperationMode != "READ_ONLY" {
		t.Errorf("READ_ONLY mapping failed: %q", defaulted.OperationMode)
	}
}

func TestParseToolArguments(t *testing.T) {
	cases := []struct {
		raw     string
		want    []string
		wantErr bool
	}{
		{"", nil, false},
		{"null", nil, false},
		{`["-sS", "http://example.com"]`, []string{"-sS", "http://example.com"}, false},
		{`{"args":["a","b"]}`, []string{"a", "b"}, false},
		{`{"args":[]}`, []string{}, false},
		{`"just-a-string"`, nil, true},
		{`{"not_args":1}`, nil, true},
		{`{"command":"curl https://example.com"}`, nil, true},
		{`{"args":"not-an-array"}`, nil, true},
		{`[1,2]`, nil, true},
	}
	for _, tc := range cases {
		got, err := parseToolArguments(tc.raw)
		if (err != nil) != tc.wantErr {
			t.Errorf("parseToolArguments(%q) error=%v, wantErr=%v", tc.raw, err, tc.wantErr)
			continue
		}
		if tc.wantErr {
			continue
		}
		if strings.Join(got, "|") != strings.Join(tc.want, "|") {
			t.Errorf("parseToolArguments(%q) = %v, want %v", tc.raw, got, tc.want)
		}
	}
}

func TestExecuteToolDispatchStreamsOutputAndCompletes(t *testing.T) {
	provider := &fakeSandbox{
		onRun: func(_ context.Context, onOutput sandbox.OutputHandler) {
			onOutput("stdout", "hello from sandbox\n")
			onOutput("stderr", "warn\n")
		},
		result: &sandbox.RunResult{TaskID: "task-tool-1", ExitCode: 0, Stdout: "hello from sandbox\n", Stderr: "warn\n"},
	}
	handler := &LocalHandler{
		sandbox:         provider,
		sandboxImage:    "alpine:3.20",
		sandboxProxyURL: "http://host.docker.internal:8080",
		sandboxCAPath:   "/state/gateway-ca.crt",
		logger:          slog.Default(),
		tasks:           map[string]context.CancelFunc{},
	}
	session := newTestSession()
	handler.OnSessionChanged(session)

	handler.runTool(context.Background(), "eng-42", &runnerv1.ExecuteToolCommand{
		TaskId:           "task-tool-1",
		ToolName:         "echo",
		ArgumentsJson:    `["hello"]`,
		TimeoutSeconds:   5,
		CheckpointNodeId: "cp-1",
	})

	events := drainEvents(session)
	var outputs []*runnerv1.ToolOutputChunk
	var completed *runnerv1.TaskCompletedEvent
	for _, event := range events {
		switch payload := event.Payload.(type) {
		case *runnerv1.RunnerEvent_ToolOutput:
			outputs = append(outputs, payload.ToolOutput)
		case *runnerv1.RunnerEvent_TaskCompleted:
			completed = payload.TaskCompleted
		}
	}
	if len(outputs) != 2 {
		t.Fatalf("tool output chunks = %d, want 2", len(outputs))
	}
	if outputs[0].TaskId != "task-tool-1" || outputs[0].Stream != "stdout" || outputs[0].Text != "hello from sandbox\n" {
		t.Errorf("unexpected output chunk: %+v", outputs[0])
	}
	if outputs[1].Stream != "stderr" || outputs[1].Seq <= outputs[0].Seq {
		t.Errorf("unexpected stderr chunk ordering: %+v", outputs[1])
	}
	if completed == nil {
		t.Fatal("missing TaskCompletedEvent")
	}
	if completed.TaskId != "task-tool-1" || completed.Status != runnerv1.TaskStatus_TASK_STATUS_SUCCEEDED || completed.ExitCode != 0 {
		t.Errorf("unexpected completion: %+v", completed)
	}
	var resultJSON map[string]any
	if err := json.Unmarshal([]byte(completed.ResultJson), &resultJSON); err != nil {
		t.Fatalf("result_json invalid: %v", err)
	}
	if resultJSON["exit_code"].(float64) != 0 {
		t.Errorf("result_json exit_code = %v", resultJSON["exit_code"])
	}
	if resultJSON["stdout"] != "hello from sandbox\n" {
		t.Errorf("result_json stdout = %v", resultJSON["stdout"])
	}
	if resultJSON["stderr"] != "warn\n" {
		t.Errorf("result_json stderr = %v", resultJSON["stderr"])
	}

	provider.mu.Lock()
	spec := provider.spec
	provider.mu.Unlock()
	if strings.Join(spec.Command, " ") != "echo hello" {
		t.Errorf("sandbox command = %v", spec.Command)
	}
	if spec.Image != "alpine:3.20" || spec.GatewayProxyURL != "http://eng-42@host.docker.internal:8080" || spec.CACertHostPath != "/state/gateway-ca.crt" {
		t.Errorf("sandbox spec not forwarded: %+v", spec)
	}
	if spec.ExtraEnv["NEMESIS_ENGAGEMENT_ID"] != "eng-42" {
		t.Errorf("sandbox engagement env missing: %+v", spec.ExtraEnv)
	}
}

func TestExecuteToolFailureAndCancellation(t *testing.T) {
	provider := &fakeSandbox{result: &sandbox.RunResult{TaskID: "t", ExitCode: -1, TimedOut: true}}
	handler := &LocalHandler{
		sandbox:         provider,
		sandboxImage:    "alpine:3.20",
		sandboxProxyURL: "http://host.docker.internal:8080",
		logger:          slog.Default(),
		tasks:           map[string]context.CancelFunc{},
	}
	session := newTestSession()
	handler.OnSessionChanged(session)
	handler.runTool(context.Background(), "", &runnerv1.ExecuteToolCommand{TaskId: "t", ToolName: "sleep"})
	events := drainEvents(session)
	var completed *runnerv1.TaskCompletedEvent
	for _, event := range events {
		if payload, ok := event.Payload.(*runnerv1.RunnerEvent_TaskCompleted); ok {
			completed = payload.TaskCompleted
		}
	}
	if completed == nil || completed.Status != runnerv1.TaskStatus_TASK_STATUS_TIMED_OUT {
		t.Fatalf("expected TIMED_OUT completion, got %+v", completed)
	}

	// CancelTaskCommand cancels the registered task and calls sandbox.Cancel.
	handler.HandleCommand(context.Background(), session, &runnerv1.ControlCommand{
		CommandId: "cmd-cancel",
		Payload: &runnerv1.ControlCommand_CancelTask{
			CancelTask: &runnerv1.CancelTaskCommand{TaskId: "task-blocked", Reason: "user"},
		},
	})
	deadline := time.Now().Add(time.Second)
	for {
		provider.mu.Lock()
		cancelled := len(provider.cancels)
		provider.mu.Unlock()
		if cancelled > 0 {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("sandbox.Cancel was not invoked for CancelTaskCommand")
		}
		time.Sleep(10 * time.Millisecond)
	}
}

func TestTaskRegistryCancel(t *testing.T) {
	handler := &LocalHandler{logger: slog.Default(), tasks: map[string]context.CancelFunc{}}
	taskCtx, done := handler.registerTask(context.Background(), "task-1", time.Minute)
	defer done()
	if handler.cancelTask("task-1") != true {
		t.Fatal("cancelTask should find the registered task")
	}
	select {
	case <-taskCtx.Done():
	case <-time.After(time.Second):
		t.Fatal("task context was not cancelled")
	}
	if handler.cancelTask("missing") {
		t.Error("cancelTask on unknown id should return false")
	}
}

func TestExecuteToolRejectsShellCommandObject(t *testing.T) {
	handler := &LocalHandler{
		sandbox:         &fakeSandbox{},
		sandboxImage:    "alpine:3.20",
		sandboxProxyURL: "http://host.docker.internal:8080",
		logger:          slog.Default(),
		tasks:           map[string]context.CancelFunc{},
	}
	session := newTestSession()
	handler.OnSessionChanged(session)
	handler.runTool(context.Background(), "", &runnerv1.ExecuteToolCommand{
		TaskId:        "task-bad-args",
		ToolName:      "bash",
		ArgumentsJson: `{"command":"curl -sS https://example.com"}`,
	})
	events := drainEvents(session)
	var completed *runnerv1.TaskCompletedEvent
	for _, event := range events {
		if payload, ok := event.Payload.(*runnerv1.RunnerEvent_TaskCompleted); ok {
			completed = payload.TaskCompleted
		}
	}
	if completed == nil {
		t.Fatal("missing TaskCompletedEvent")
	}
	if completed.Status != runnerv1.TaskStatus_TASK_STATUS_FAILED {
		t.Fatalf("status = %v, want FAILED", completed.Status)
	}
	if !strings.Contains(completed.ErrorMessage, `{"args": [...]}`) {
		t.Fatalf("error message missing schema hint: %q", completed.ErrorMessage)
	}
}
