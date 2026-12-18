package replay

import (
	"context"
	"encoding/json"
	"io"
	"net"
	"net/http"
	"net/url"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/X9st/NemesisX/services/execution-node/internal/gateway"
)

type replaySink struct {
	mu       sync.Mutex
	traffic  []gateway.TrafficRecord
	evidence []gateway.EvidenceCapsule
	alerts   []gateway.GatewayAlert
}

func (s *replaySink) OnTraffic(records []gateway.TrafficRecord) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.traffic = append(s.traffic, records...)
}

func (s *replaySink) OnAlert(alert gateway.GatewayAlert) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.alerts = append(s.alerts, alert)
}

func (s *replaySink) OnEvidence(capsule gateway.EvidenceCapsule) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.evidence = append(s.evidence, capsule)
	return nil
}

func (s *replaySink) snapshot() ([]gateway.TrafficRecord, []gateway.EvidenceCapsule) {
	s.mu.Lock()
	defer s.mu.Unlock()
	return append([]gateway.TrafficRecord(nil), s.traffic...),
		append([]gateway.EvidenceCapsule(nil), s.evidence...)
}

func replayPolicy() gateway.Policy {
	return gateway.Policy{
		EngagementID:  "eng-replay",
		OperationMode: gateway.ModeActiveVerify,
		ScopeRules: []gateway.ScopeRule{
			{RuleID: "allow-loopback", Effect: gateway.EffectAllow, MatchType: gateway.MatchCIDR, Pattern: "127.0.0.1/32"},
		},
		SafetyPolicy: gateway.SafetyPolicy{
			MaxQPS:                    1000,
			BreakerErrorRateThreshold: 0.9,
			BreakerWindowSeconds:      10,
		},
	}
}

func newReplayExecutor(t *testing.T, policy gateway.Policy) (*Executor, *replaySink) {
	t.Helper()
	ca, err := gateway.NewCertificateAuthority("Replay Test CA")
	if err != nil {
		t.Fatalf("new CA: %v", err)
	}
	sink := &replaySink{}
	gw := gateway.New(ca, gateway.WithSink(sink), gateway.WithTelemetryBatch(1, 5*time.Millisecond))
	if err := gw.SyncPolicy(policy); err != nil {
		t.Fatalf("sync policy: %v", err)
	}
	ln, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		t.Fatalf("listen gateway: %v", err)
	}
	srv := &http.Server{Handler: gw}
	go func() { _ = srv.Serve(ln) }()
	t.Cleanup(func() {
		_ = srv.Close()
		gw.Close()
	})
	proxyURL, err := url.Parse("http://" + ln.Addr().String())
	if err != nil {
		t.Fatalf("parse proxy url: %v", err)
	}
	exec, err := NewExecutor(Options{ProxyURL: proxyURL, RootCAPEM: ca.CertPEM, Timeout: 5 * time.Second})
	if err != nil {
		t.Fatalf("new executor: %v", err)
	}
	return exec, sink
}

func startIDORBackend(t *testing.T, mode string) string {
	t.Helper()
	ln, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		t.Fatalf("listen backend: %v", err)
	}
	handler := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/api/v1/auth/login":
			if r.Method != http.MethodPost {
				w.WriteHeader(http.StatusMethodNotAllowed)
				return
			}
			body, _ := io.ReadAll(r.Body)
			var creds struct {
				Email    string `json:"email"`
				Password string `json:"password"`
			}
			if err := json.Unmarshal(body, &creds); err != nil ||
				creds.Email != "attacker@example.com" || creds.Password != "s3cret" {
				w.WriteHeader(http.StatusUnauthorized)
				_, _ = w.Write([]byte(`{"error":"invalid credentials"}`))
				return
			}
			if mode == "auth_broken" {
				w.WriteHeader(http.StatusUnauthorized)
				_, _ = w.Write([]byte(`{"error":"invalid credentials"}`))
				return
			}
			w.Header().Set("Content-Type", "application/json")
			_, _ = w.Write([]byte(`{"data":{"access_token":"tok-abc"}}`))
		case "/api/v1/orders/10086":
			if r.Header.Get("Authorization") != "Bearer tok-abc" {
				w.WriteHeader(http.StatusUnauthorized)
				_, _ = w.Write([]byte(`{"error":"missing token"}`))
				return
			}
			switch mode {
			case "fixed":
				w.WriteHeader(http.StatusForbidden)
				_, _ = w.Write([]byte(`{"error":"Access Denied"}`))
			case "core500":
				w.WriteHeader(http.StatusInternalServerError)
				_, _ = w.Write([]byte(`{"error":"internal"}`))
			case "field_gone":
				w.Header().Set("Content-Type", "application/json")
				_, _ = w.Write([]byte(`{"data":{"order_id":"10086"}}`))
			default:
				w.Header().Set("Content-Type", "application/json")
				_, _ = w.Write([]byte(`{"data":{"owner_phone":"13800000000"}}`))
			}
		default:
			w.WriteHeader(http.StatusNotFound)
		}
	})
	srv := &http.Server{Handler: handler}
	go func() { _ = srv.Serve(ln) }()
	t.Cleanup(func() { _ = srv.Close() })
	return "http://" + ln.Addr().String()
}

func sampleInput(baseURL string) Input {
	return Input{
		Target:           map[string]string{"base_url": baseURL},
		Vault:            map[string]string{"attacker_email": "attacker@example.com", "attacker_pass": "s3cret"},
		EngagementID:     "eng-replay",
		CheckpointNodeID: "cp-replay-1",
	}
}

func TestExecuteStillVulnerableViaGateway(t *testing.T) {
	exec, sink := newReplayExecutor(t, replayPolicy())
	baseURL := startIDORBackend(t, "vulnerable")

	result, err := exec.Run(context.Background(), sampleYAML, sampleInput(baseURL))
	if err != nil {
		t.Fatalf("run playbook: %v", err)
	}
	if result.Verdict != VerdictStillVulnerable {
		t.Fatalf("verdict = %s (%s), want STILL_VULNERABLE", result.Verdict, result.Reason)
	}
	if len(result.Steps) != 2 {
		t.Fatalf("steps = %d, want 2", len(result.Steps))
	}
	if got := result.Steps[0].Extracted["attacker_token"]; got != "tok-abc" {
		t.Errorf("extracted token = %q, want tok-abc", got)
	}
	if !result.Steps[0].Passed || !result.Steps[1].Passed {
		t.Errorf("both steps should pass: %+v", result.Steps)
	}

	traffic, evidence := sink.snapshot()
	if len(traffic) != 2 || len(evidence) != 2 {
		t.Fatalf("gateway traffic=%d evidence=%d, want 2/2", len(traffic), len(evidence))
	}
	for _, record := range traffic {
		if record.EngagementID != "eng-replay" || record.CheckpointNodeID != "cp-replay-1" || record.BlockReason != "" {
			t.Errorf("unexpected gateway telemetry: %+v", record)
		}
	}
}

func TestExecuteFixedWhenCoreAssertionsFail(t *testing.T) {
	exec, _ := newReplayExecutor(t, replayPolicy())
	baseURL := startIDORBackend(t, "fixed")

	result, err := exec.Run(context.Background(), sampleYAML, sampleInput(baseURL))
	if err != nil {
		t.Fatalf("run playbook: %v", err)
	}
	if result.Verdict != VerdictFixed {
		t.Fatalf("verdict = %s (%s), want FIXED", result.Verdict, result.Reason)
	}
	if !result.Steps[0].Passed {
		t.Error("precondition login step should pass")
	}
	if result.Steps[1].Passed || result.Steps[1].StatusCode != http.StatusForbidden {
		t.Errorf("core step should fail with 403: %+v", result.Steps[1])
	}
}

func TestExecuteFixedWhenLeakedFieldDisappears(t *testing.T) {
	exec, _ := newReplayExecutor(t, replayPolicy())
	baseURL := startIDORBackend(t, "field_gone")

	result, err := exec.Run(context.Background(), sampleYAML, sampleInput(baseURL))
	if err != nil {
		t.Fatalf("run playbook: %v", err)
	}
	if result.Verdict != VerdictFixed {
		t.Fatalf("verdict = %s (%s), want FIXED when leaked field is gone", result.Verdict, result.Reason)
	}
	if result.Steps[1].Passed {
		t.Error("core step jsonpath_exists assertion should fail")
	}
}

func TestExecuteInconclusiveWhenAuthPreconditionFails(t *testing.T) {
	exec, _ := newReplayExecutor(t, replayPolicy())
	baseURL := startIDORBackend(t, "auth_broken")

	result, err := exec.Run(context.Background(), sampleYAML, sampleInput(baseURL))
	if err != nil {
		t.Fatalf("run playbook: %v", err)
	}
	if result.Verdict != VerdictInconclusive {
		t.Fatalf("verdict = %s (%s), want INCONCLUSIVE", result.Verdict, result.Reason)
	}
	if len(result.Steps) != 1 {
		t.Errorf("execution should stop at failed precondition, steps=%d", len(result.Steps))
	}
}

func TestExecuteInconclusiveOnCoreServerError(t *testing.T) {
	exec, _ := newReplayExecutor(t, replayPolicy())
	baseURL := startIDORBackend(t, "core500")

	result, err := exec.Run(context.Background(), sampleYAML, sampleInput(baseURL))
	if err != nil {
		t.Fatalf("run playbook: %v", err)
	}
	if result.Verdict != VerdictInconclusive {
		t.Fatalf("verdict = %s (%s), want INCONCLUSIVE on HTTP 500", result.Verdict, result.Reason)
	}
	if result.Steps[1].StatusCode != http.StatusInternalServerError {
		t.Errorf("core status = %d, want 500", result.Steps[1].StatusCode)
	}
}

func TestExecuteInconclusiveWhenGatewayBlocks(t *testing.T) {
	policy := replayPolicy()
	policy.SafetyPolicy.BlockedRequestPatterns = []string{`(?i)/orders`}
	exec, sink := newReplayExecutor(t, policy)
	baseURL := startIDORBackend(t, "vulnerable")

	result, err := exec.Run(context.Background(), sampleYAML, sampleInput(baseURL))
	if err != nil {
		t.Fatalf("run playbook: %v", err)
	}
	if result.Verdict != VerdictInconclusive {
		t.Fatalf("verdict = %s (%s), want INCONCLUSIVE when gateway blocks", result.Verdict, result.Reason)
	}
	if !strings.Contains(result.Reason, "safety gateway") {
		t.Errorf("reason should mention safety gateway: %q", result.Reason)
	}
	if result.Steps[1].BlockReason != gateway.ReasonDestructive {
		t.Errorf("core step block reason = %q, want %s", result.Steps[1].BlockReason, gateway.ReasonDestructive)
	}
	traffic, _ := sink.snapshot()
	if len(traffic) != 2 || traffic[1].BlockReason != gateway.ReasonDestructive {
		t.Errorf("gateway telemetry should record the block: %+v", traffic)
	}
}

func TestExecuteInconclusiveOnUnreachableTarget(t *testing.T) {
	exec, _ := newReplayExecutor(t, replayPolicy())
	result, err := exec.Run(context.Background(), sampleYAML, sampleInput("http://127.0.0.1:1"))
	if err != nil {
		t.Fatalf("run playbook: %v", err)
	}
	if result.Verdict != VerdictInconclusive {
		t.Fatalf("verdict = %s (%s), want INCONCLUSIVE on unreachable target", result.Verdict, result.Reason)
	}
}

func TestRunUndefinedTemplateYieldsInconclusive(t *testing.T) {
	exec, _ := newReplayExecutor(t, replayPolicy())
	baseURL := startIDORBackend(t, "vulnerable")
	bad := strings.Replace(sampleYAML, "{{victim_order_id}}", "{{missing_var}}", 1)
	result, err := exec.Run(context.Background(), bad, sampleInput(baseURL))
	if err != nil {
		t.Fatalf("run should not fail globally: %v", err)
	}
	if result.Verdict != VerdictInconclusive {
		t.Fatalf("verdict = %s, want INCONCLUSIVE on undefined template variable", result.Verdict)
	}
	found := false
	for _, step := range result.Steps {
		if strings.Contains(step.Error, "missing_var") {
			found = true
		}
	}
	if !found {
		t.Errorf("step error should mention missing_var: %+v", result.Steps)
	}
}

func TestRunInvalidPlaybookErrors(t *testing.T) {
	exec, _ := newReplayExecutor(t, replayPolicy())
	if _, err := exec.Run(context.Background(), "steps: []", sampleInput("http://127.0.0.1:1")); err == nil {
		t.Error("invalid playbook should fail before execution")
	}
}
