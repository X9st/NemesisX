package gateway

import (
	"bufio"
	"encoding/base64"
	"fmt"
	"io"
	"net"
	"net/http"
	"strings"
	"testing"
	"time"
)

func TestProxyPlainHTTPForwardsAndCapturesEvidence(t *testing.T) {
	env := newGatewayEnv(t)
	backend, hits := newCountingBackend(t, func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"ok":true,"path":"` + r.URL.Path + `"}`))
	})
	if err := env.syncPolicy(allowLocalPolicy("eng-http")); err != nil {
		t.Fatalf("sync policy: %v", err)
	}

	resp, err := env.client.Get(backend.URL + "/hello?x=1")
	if err != nil {
		t.Fatalf("proxy request failed: %v", err)
	}
	body, _ := io.ReadAll(resp.Body)
	_ = resp.Body.Close()
	if resp.StatusCode != http.StatusOK || !strings.Contains(string(body), `"path":"/hello"`) {
		t.Fatalf("unexpected response: %d %s", resp.StatusCode, body)
	}
	if hits.Load() != 1 {
		t.Fatalf("backend hits = %d, want 1", hits.Load())
	}

	traffic := env.sink.Traffic()
	if len(traffic) != 1 {
		t.Fatalf("telemetry records = %d, want 1", len(traffic))
	}
	record := traffic[0]
	if record.StatusCode != 200 || record.Method != "GET" || record.EngagementID != "eng-http" {
		t.Errorf("unexpected telemetry: %+v", record)
	}
	if record.BlockReason != "" || record.EvidenceSHA256 == "" || record.ResponseBytes == 0 {
		t.Errorf("telemetry evidence fields missing: %+v", record)
	}
	if !strings.HasPrefix(record.URL, backend.URL+"/hello?x=1") {
		t.Errorf("telemetry URL = %q", record.URL)
	}

	evidence := env.sink.Evidence()
	if len(evidence) != 1 {
		t.Fatalf("evidence capsules = %d, want 1", len(evidence))
	}
	capsule := evidence[0]
	if capsule.SHA256 != record.EvidenceSHA256 || sha256Hex(capsule.Data) != capsule.SHA256 {
		t.Error("evidence sha256 must match telemetry and actual bytes")
	}
	if capsule.EngagementID != "eng-http" || capsule.ContentType != EvidenceContentType {
		t.Errorf("unexpected capsule metadata: %+v", capsule)
	}
	dump := gunzip(t, capsule.Data)
	if !strings.Contains(dump, "GET /hello?x=1 HTTP/1.1") || !strings.Contains(dump, `"path":"/hello"`) {
		t.Errorf("evidence dump missing exchange: %q", dump)
	}
}

func TestProxyBlocksOutOfScopeHostWith403(t *testing.T) {
	env := newGatewayEnv(t)
	backend, hits := newCountingBackend(t, func(w http.ResponseWriter, _ *http.Request) {
		_, _ = w.Write([]byte("should never be reached"))
	})
	policy := Policy{
		EngagementID:  "eng-scope",
		OperationMode: ModeActiveVerify,
		ScopeRules: []ScopeRule{
			{RuleID: "allow-only", Effect: EffectAllow, MatchType: MatchDomainWildcard, Pattern: "only.example.com"},
		},
	}
	if err := env.syncPolicy(policy); err != nil {
		t.Fatalf("sync: %v", err)
	}

	resp, err := env.client.Get(backend.URL + "/")
	if err != nil {
		t.Fatalf("request through proxy: %v", err)
	}
	_, _ = io.Copy(io.Discard, resp.Body)
	_ = resp.Body.Close()

	if resp.StatusCode != http.StatusForbidden {
		t.Fatalf("status = %d, want 403", resp.StatusCode)
	}
	if got := resp.Header.Get("X-Nemesis-Block-Reason"); got != ReasonOutOfScope {
		t.Errorf("block reason header = %q, want %q", got, ReasonOutOfScope)
	}
	if hits.Load() != 0 {
		t.Error("out-of-scope request must never reach the target")
	}
	if len(env.sink.Evidence()) != 0 {
		t.Error("blocked request should not produce an evidence capsule")
	}
	traffic := env.sink.Traffic()
	if len(traffic) != 1 || traffic[0].BlockReason != ReasonOutOfScope || traffic[0].StatusCode != 403 {
		t.Fatalf("blocked telemetry mismatch: %+v", traffic)
	}
}

func TestProxyBlocksDNSRebindingToPrivateIP(t *testing.T) {
	env := newGatewayEnv(t)
	backend, hits := newCountingBackend(t, func(w http.ResponseWriter, _ *http.Request) {
		_, _ = w.Write([]byte("internal secret"))
	})
	// Derive http://localhost:<port>/steal from the backend address.
	addr := strings.TrimPrefix(backend.URL, "http://")
	port := addr[strings.LastIndex(addr, ":"):]
	target := "http://localhost" + port + "/steal"

	policy := Policy{
		EngagementID:  "eng-rebind",
		OperationMode: ModeActiveVerify,
		ScopeRules: []ScopeRule{
			// "localhost" is explicitly allowed by domain rule, but the
			// resolved loopback IP has no ALLOW CIDR rule, so dial-time
			// control will reject it (SSRF / DNS rebinding defense).
			{RuleID: "allow-localhost", Effect: EffectAllow, MatchType: MatchDomainWildcard, Pattern: "localhost"},
		},
	}
	if err := env.syncPolicy(policy); err != nil {
		t.Fatalf("sync: %v", err)
	}

	resp, err := env.client.Get(target)
	if err != nil {
		t.Fatalf("request through proxy failed: %v", err)
	}
	_, _ = io.Copy(io.Discard, resp.Body)
	_ = resp.Body.Close()
	if resp.StatusCode != http.StatusForbidden {
		t.Fatalf("status = %d, want 403 (body should not leak)", resp.StatusCode)
	}
	if got := resp.Header.Get("X-Nemesis-Block-Reason"); got != ReasonOutOfScope {
		t.Errorf("block reason = %q, want OUT_OF_SCOPE", got)
	}
	if hits.Load() != 0 {
		t.Error("private target must never be dialed")
	}
}

func TestProxyHTTPSMITMForwardsAndTraces(t *testing.T) {
	env := newGatewayEnv(t)
	tlsBackend := newLocalTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/plain")
		_, _ = w.Write([]byte("secure-hello " + r.URL.Path))
	}))
	t.Cleanup(tlsBackend.Close)
	if err := env.syncPolicy(allowLocalPolicy("eng-tls")); err != nil {
		t.Fatalf("sync: %v", err)
	}

	resp, err := env.client.Get(tlsBackend.URL + "/secure?q=1")
	if err != nil {
		t.Fatalf("HTTPS MITM request failed: %v", err)
	}
	body, _ := io.ReadAll(resp.Body)
	_ = resp.Body.Close()
	if resp.StatusCode != http.StatusOK || string(body) != "secure-hello /secure" {
		t.Fatalf("unexpected MITM response: %d %q", resp.StatusCode, body)
	}
	if env.ca.LeafCacheLen() == 0 {
		t.Error("expected an in-memory leaf certificate to be issued")
	}
	traffic := env.sink.Traffic()
	if len(traffic) != 1 || !strings.HasPrefix(traffic[0].URL, "https://127.0.0.1:") {
		t.Fatalf("unexpected telemetry: %+v", traffic)
	}
	evidence := env.sink.Evidence()
	if len(evidence) != 1 {
		t.Fatalf("evidence capsules = %d, want 1", len(evidence))
	}
	dump := gunzip(t, evidence[0].Data)
	if !strings.Contains(dump, "GET /secure?q=1 HTTP/1.1") || !strings.Contains(dump, "secure-hello /secure") {
		t.Errorf("HTTPS evidence dump incomplete: %q", dump)
	}
}

func TestProxyConnectRejectedBeforeTunnel(t *testing.T) {
	env := newGatewayEnv(t)
	conn, err := net.Dial("tcp", env.proxyServer.Listener.Addr().String())
	if err != nil {
		t.Fatalf("dial proxy: %v", err)
	}
	defer func() { _ = conn.Close() }()
	_, _ = fmt.Fprintf(conn, "CONNECT 127.0.0.1:443 HTTP/1.1\r\nHost: 127.0.0.1:443\r\n\r\n")
	resp, err := http.ReadResponse(bufio.NewReader(conn), &http.Request{Method: http.MethodConnect})
	if err != nil {
		t.Fatalf("read CONNECT response: %v", err)
	}
	defer func() { _ = resp.Body.Close() }()
	if resp.StatusCode != http.StatusForbidden {
		t.Fatalf("CONNECT status = %d, want 403", resp.StatusCode)
	}
	if got := resp.Header.Get("X-Nemesis-Block-Reason"); got != ReasonNoPolicy {
		t.Errorf("block reason = %q, want NO_POLICY", got)
	}
}

func TestProxyReadOnlyModeBlocksWritesAndGraphQLMutations(t *testing.T) {
	env := newGatewayEnv(t)
	backend, hits := newCountingBackend(t, func(w http.ResponseWriter, _ *http.Request) {
		_, _ = w.Write([]byte("ok"))
	})
	policy := allowLocalPolicy("eng-ro")
	policy.OperationMode = ModeReadOnly
	policy.SafetyPolicy.ReadOnlyAllowlistPaths = []string{"/login"}
	if err := env.syncPolicy(policy); err != nil {
		t.Fatalf("sync: %v", err)
	}

	resp, err := env.client.Get(backend.URL + "/public")
	if err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("GET should pass in READ_ONLY: %v %v", err, resp)
	}
	_ = resp.Body.Close()

	resp, err = env.client.Post(backend.URL+"/orders", "application/json", strings.NewReader(`{"x":1}`))
	if err != nil {
		t.Fatalf("POST request error: %v", err)
	}
	_ = resp.Body.Close()
	if resp.StatusCode != http.StatusForbidden || resp.Header.Get("X-Nemesis-Block-Reason") != ReasonReadOnly {
		t.Fatalf("POST should be READ_ONLY_BLOCKED: %d %q", resp.StatusCode, resp.Header.Get("X-Nemesis-Block-Reason"))
	}

	resp, err = env.client.Post(backend.URL+"/login", "application/json", strings.NewReader(`{"email":"a"}`))
	if err != nil {
		t.Fatalf("allowlisted login error: %v", err)
	}
	_ = resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("allowlisted login should pass, got %d", resp.StatusCode)
	}

	resp, err = env.client.Post(backend.URL+"/graphql", "application/json",
		strings.NewReader(`{"query":"mutation { deleteEverything }"}`))
	if err != nil {
		t.Fatalf("mutation request error: %v", err)
	}
	_ = resp.Body.Close()
	if resp.StatusCode != http.StatusForbidden || resp.Header.Get("X-Nemesis-Block-Reason") != ReasonReadOnly {
		t.Fatalf("GraphQL mutation should be READ_ONLY_BLOCKED: %d %q", resp.StatusCode, resp.Header.Get("X-Nemesis-Block-Reason"))
	}
	if hits.Load() != 2 {
		t.Errorf("backend hits = %d, want 2 (GET + login only)", hits.Load())
	}

	blocked := 0
	for _, record := range env.sink.Traffic() {
		if record.BlockReason == ReasonReadOnly {
			blocked++
		}
	}
	if blocked != 2 {
		t.Errorf("telemetry READ_ONLY_BLOCKED records = %d, want 2", blocked)
	}
}

func TestProxyActiveVerifyBlocksDestructivePatterns(t *testing.T) {
	env := newGatewayEnv(t)
	backend, hits := newCountingBackend(t, func(w http.ResponseWriter, _ *http.Request) {
		_, _ = w.Write([]byte("ok"))
	})
	policy := allowLocalPolicy("eng-active")
	policy.OperationMode = ModeActiveVerify
	if err := env.syncPolicy(policy); err != nil {
		t.Fatalf("sync: %v", err)
	}
	resp, err := env.client.Post(backend.URL+"/query", "application/json",
		strings.NewReader(`{"q":"DROP TABLE users"}`))
	if err != nil {
		t.Fatalf("destructive request error: %v", err)
	}
	_ = resp.Body.Close()
	if resp.StatusCode != http.StatusForbidden || resp.Header.Get("X-Nemesis-Block-Reason") != ReasonDestructive {
		t.Fatalf("destructive payload should be blocked: %d %q", resp.StatusCode, resp.Header.Get("X-Nemesis-Block-Reason"))
	}
	if hits.Load() != 0 {
		t.Error("destructive request must not reach target")
	}
}

func TestProxyCircuitBreakerOpensAndAlerts(t *testing.T) {
	env := newGatewayEnv(t)
	backend, hits := newCountingBackend(t, func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusServiceUnavailable)
		_, _ = w.Write([]byte("draining"))
	})
	policy := allowLocalPolicy("eng-cb")
	policy.SafetyPolicy.BreakerErrorRateThreshold = 0.3
	if err := env.syncPolicy(policy); err != nil {
		t.Fatalf("sync: %v", err)
	}

	for i := 0; i < 5; i++ {
		resp, err := env.client.Get(backend.URL + "/health")
		if err != nil {
			t.Fatalf("request %d error: %v", i, err)
		}
		_ = resp.Body.Close()
		if resp.StatusCode != http.StatusServiceUnavailable {
			t.Fatalf("request %d status = %d, want forwarded 503", i, resp.StatusCode)
		}
		if resp.Header.Get("X-Nemesis-Block-Reason") != "" {
			t.Fatalf("request %d should be forwarded, not gateway-blocked", i)
		}
	}

	if !waitForCondition(t, 2*time.Second, func() bool {
		for _, alert := range env.sink.Alerts() {
			if alert.Type == AlertTargetDegraded {
				return true
			}
		}
		return false
	}) {
		t.Fatal("expected TARGET_DEGRADED alert after failure threshold")
	}

	resp, err := env.client.Get(backend.URL + "/health")
	if err != nil {
		t.Fatalf("blocked request error: %v", err)
	}
	_ = resp.Body.Close()
	if resp.StatusCode != http.StatusServiceUnavailable || resp.Header.Get("X-Nemesis-Block-Reason") != ReasonCircuitOpen {
		t.Fatalf("6th request should be CIRCUIT_OPEN: %d %q", resp.StatusCode, resp.Header.Get("X-Nemesis-Block-Reason"))
	}
	if hits.Load() != 5 {
		t.Errorf("backend hits = %d, want 5 (circuit must stop traffic)", hits.Load())
	}
}

func TestProxyRateLimitsPerHost(t *testing.T) {
	env := newGatewayEnv(t)
	backend, hits := newCountingBackend(t, func(w http.ResponseWriter, _ *http.Request) {
		_, _ = w.Write([]byte("ok"))
	})
	policy := allowLocalPolicy("eng-rl")
	policy.SafetyPolicy.MaxQPS = 1
	if err := env.syncPolicy(policy); err != nil {
		t.Fatalf("sync: %v", err)
	}
	resp, err := env.client.Get(backend.URL + "/a")
	if err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("first request should pass: %v", err)
	}
	_ = resp.Body.Close()
	resp, err = env.client.Get(backend.URL + "/b")
	if err != nil {
		t.Fatalf("second request error: %v", err)
	}
	_ = resp.Body.Close()
	if resp.StatusCode != http.StatusTooManyRequests || resp.Header.Get("X-Nemesis-Block-Reason") != ReasonRateLimited {
		t.Fatalf("second request should be RATE_LIMITED: %d %q", resp.StatusCode, resp.Header.Get("X-Nemesis-Block-Reason"))
	}
	if hits.Load() != 1 {
		t.Errorf("backend hits = %d, want 1", hits.Load())
	}
}

func TestProxyWAFAwarenessRaisesAlert(t *testing.T) {
	env := newGatewayEnv(t)
	backend, hits := newCountingBackend(t, func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Server", "cloudflare")
		w.Header().Set("Cf-Ray", "8abc123-SJC")
		w.WriteHeader(http.StatusForbidden)
		_, _ = w.Write([]byte("Attention Required! | Cloudflare"))
	})
	if err := env.syncPolicy(allowLocalPolicy("eng-waf")); err != nil {
		t.Fatalf("sync: %v", err)
	}
	for i := 0; i < 2; i++ {
		resp, err := env.client.Get(backend.URL + "/")
		if err != nil {
			t.Fatalf("request %d error: %v", i, err)
		}
		_ = resp.Body.Close()
	}
	if hits.Load() != 2 {
		t.Fatalf("backend hits = %d, want 2", hits.Load())
	}
	var wafAlert *GatewayAlert
	for _, alert := range env.sink.Alerts() {
		if alert.Type == AlertWAFDetected {
			a := alert
			wafAlert = &a
		}
	}
	if wafAlert == nil {
		t.Fatal("expected WAF_DETECTED alert after repeated fingerprints")
	}
	if wafAlert.EngagementID != "eng-waf" || !strings.Contains(wafAlert.Detail, "cloudflare") {
		t.Errorf("unexpected WAF alert: %+v", *wafAlert)
	}
}

func TestProxyRoutesEngagementContextAndCheckpointFromHeaders(t *testing.T) {
	env := newGatewayEnv(t)
	backend, hits := newCountingBackend(t, func(w http.ResponseWriter, _ *http.Request) {
		_, _ = w.Write([]byte("ok"))
	})
	if err := env.syncPolicy(allowLocalPolicy("eng-a")); err != nil {
		t.Fatalf("sync a: %v", err)
	}
	strict := Policy{
		EngagementID:  "eng-b",
		OperationMode: ModeActiveVerify,
		ScopeRules: []ScopeRule{
			{RuleID: "allow-other", Effect: EffectAllow, MatchType: MatchDomainWildcard, Pattern: "other.example.com"},
		},
	}
	if err := env.syncPolicy(strict); err != nil {
		t.Fatalf("sync b: %v", err)
	}

	req, _ := http.NewRequest(http.MethodGet, backend.URL+"/x", nil)
	req.Header.Set("X-Nemesis-Engagement-Id", "eng-b")
	resp, err := env.client.Do(req)
	if err != nil {
		t.Fatalf("request eng-b: %v", err)
	}
	_ = resp.Body.Close()
	if resp.StatusCode != http.StatusForbidden || resp.Header.Get("X-Nemesis-Block-Reason") != ReasonOutOfScope {
		t.Fatalf("eng-b policy should block 127.0.0.1, got %d", resp.StatusCode)
	}

	req, _ = http.NewRequest(http.MethodGet, backend.URL+"/x", nil)
	req.Header.Set("X-Nemesis-Engagement-Id", "eng-a")
	req.Header.Set("X-Nemesis-Checkpoint-Id", "cp-42")
	resp, err = env.client.Do(req)
	if err != nil {
		t.Fatalf("request eng-a: %v", err)
	}
	_ = resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("eng-a policy should allow, got %d", resp.StatusCode)
	}
	if hits.Load() != 1 {
		t.Errorf("backend hits = %d, want 1 (only eng-a request)", hits.Load())
	}
	found := false
	for _, record := range env.sink.Traffic() {
		if record.EngagementID == "eng-a" && record.CheckpointNodeID == "cp-42" && record.StatusCode == 200 {
			found = true
		}
	}
	if !found {
		t.Errorf("telemetry should carry engagement/checkpoint context: %+v", env.sink.Traffic())
	}
}

func TestPolicyStoreFailsClosedWithoutEngagementID(t *testing.T) {
	store := NewPolicyStore()
	if _, ok := store.Resolve(""); ok {
		t.Fatal("empty engagement id must not resolve any policy")
	}
	if err := store.Sync(allowLocalPolicy("eng-only")); err != nil {
		t.Fatalf("sync: %v", err)
	}
	if _, ok := store.Resolve(""); ok {
		t.Fatal("empty engagement id must still fail closed after sync")
	}
	if _, ok := store.Resolve("other-eng"); ok {
		t.Fatal("unknown engagement id must fail closed")
	}
	if _, ok := store.Resolve("eng-only"); !ok {
		t.Fatal("explicit engagement id should resolve its own policy")
	}
}

func TestProxyRejectsRequestWithoutEngagementContext(t *testing.T) {
	env := newGatewayEnv(t)
	backend, hits := newCountingBackend(t, func(w http.ResponseWriter, _ *http.Request) {
		_, _ = w.Write([]byte("ok"))
	})
	if err := env.syncPolicy(allowLocalPolicy("eng-ctx")); err != nil {
		t.Fatalf("sync: %v", err)
	}
	raw := &http.Client{Transport: &http.Transport{Proxy: http.ProxyURL(env.proxyURL)}}
	resp, err := raw.Get(backend.URL + "/no-context")
	if err != nil {
		t.Fatalf("request through proxy: %v", err)
	}
	_ = resp.Body.Close()
	if resp.StatusCode != http.StatusForbidden || resp.Header.Get("X-Nemesis-Block-Reason") != ReasonNoPolicy {
		t.Fatalf("missing engagement context must fail closed, got %d %q", resp.StatusCode, resp.Header.Get("X-Nemesis-Block-Reason"))
	}
	if hits.Load() != 0 {
		t.Fatalf("backend hits = %d, want 0", hits.Load())
	}
}

func TestProxyContextReadsEngagementFromProxyAuthorization(t *testing.T) {
	req, _ := http.NewRequest(http.MethodGet, "http://target.example/", nil)
	credentials := base64.StdEncoding.EncodeToString([]byte("eng-sandbox:cp-9"))
	req.Header.Set("Proxy-Authorization", "Basic "+credentials)
	engID, checkpointID := proxyContext(req)
	if engID != "eng-sandbox" || checkpointID != "cp-9" {
		t.Fatalf("proxyContext = (%q, %q), want (eng-sandbox, cp-9)", engID, checkpointID)
	}
}
