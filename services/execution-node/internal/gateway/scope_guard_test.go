package gateway

import (
	"errors"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestMatchDomain(t *testing.T) {
	cases := []struct {
		pattern string
		host    string
		want    bool
	}{
		{"example.com", "example.com", true},
		{"Example.COM", "api.example.com", false},
		{"*.example.com", "api.example.com", true},
		{"*.example.com", "a.b.example.com", true},
		{"*.example.com", "example.com", false},
		{"*.example.com", "badexample.com", false},
		{"*", "anything.internal", true},
		{"example.com.", "example.com", true},
		{"", "example.com", false},
	}
	for _, tc := range cases {
		if got := MatchDomain(tc.pattern, tc.host); got != tc.want {
			t.Errorf("MatchDomain(%q, %q) = %v, want %v", tc.pattern, tc.host, got, tc.want)
		}
	}
}

func TestScopeEnforcerAllowDenyAndDefaults(t *testing.T) {
	enforcer, err := NewScopeEnforcer([]ScopeRule{
		{RuleID: "allow-domains", Effect: EffectAllow, MatchType: MatchDomainWildcard, Pattern: "*.example.com"},
		{RuleID: "deny-admin", Effect: EffectDeny, MatchType: MatchDomainWildcard, Pattern: "admin.example.com"},
		{RuleID: "allow-port-https", Effect: EffectAllow, MatchType: MatchPortRange, Pattern: "443,8443-8444"},
		{RuleID: "deny-url-export", Effect: EffectDeny, MatchType: MatchURLRegex, Pattern: `.*/export.*`},
	})
	if err != nil {
		t.Fatalf("compile scope: %v", err)
	}

	if !enforcer.Authorize("api.example.com", 443, "https://api.example.com/v1") {
		t.Error("allowed domain should pass")
	}
	if enforcer.Authorize("admin.example.com", 443, "https://admin.example.com/") {
		t.Error("DENY must win over ALLOW")
	}
	if enforcer.Authorize("evil.com", 8080, "http://evil.com:8080/") {
		t.Error("unmatched host and port must default to deny")
	}
	if enforcer.Authorize("api.example.com", 443, "https://api.example.com/export/users") {
		t.Error("DENY URL regex must block")
	}
	if !enforcer.Authorize("other.net", 8444, "https://other.net/") {
		t.Error("port rule ALLOW should pass")
	}
	if enforcer.Authorize("other.net", 22, "https://other.net/") {
		t.Error("unmatched port and host must deny")
	}
	if enforcer.Authorize("api.example.com", 443, "https://api.example.com/export") {
		t.Error("deny regex must apply to full URL")
	}
}

func TestScopeEnforcerEmptyRulesDenyAll(t *testing.T) {
	enforcer, err := NewScopeEnforcer(nil)
	if err != nil {
		t.Fatalf("compile empty scope: %v", err)
	}
	if enforcer.Authorize("api.example.com", 443, "https://api.example.com/") {
		t.Error("empty scope must deny everything")
	}
}

func TestScopeEnforcerRejectsInvalidRules(t *testing.T) {
	invalid := []ScopeRule{
		{RuleID: "bad-cidr", Effect: EffectAllow, MatchType: MatchCIDR, Pattern: "not-a-cidr"},
		{RuleID: "bad-regex", Effect: EffectAllow, MatchType: MatchURLRegex, Pattern: "(["},
		{RuleID: "bad-port", Effect: EffectAllow, MatchType: MatchPortRange, Pattern: "99999"},
		{RuleID: "bad-effect", Effect: "MAYBE", MatchType: MatchDomainWildcard, Pattern: "example.com"},
		{RuleID: "bad-type", Effect: EffectAllow, MatchType: "REGEX_LIKE", Pattern: "x"},
		{RuleID: "empty", Effect: EffectAllow, MatchType: MatchCIDR, Pattern: " "},
	}
	for _, rule := range invalid {
		if _, err := NewScopeEnforcer([]ScopeRule{rule}); err == nil {
			t.Errorf("rule %s should fail to compile", rule.RuleID)
		}
	}
}

func TestScopeResolvedIPRejectsPrivateUnlessCIDRAllowed(t *testing.T) {
	domainOnly, err := NewScopeEnforcer([]ScopeRule{
		{RuleID: "allow-domain", Effect: EffectAllow, MatchType: MatchDomainWildcard, Pattern: "*.example.com"},
	})
	if err != nil {
		t.Fatalf("compile: %v", err)
	}
	for _, addr := range []string{"127.0.0.1", "10.0.0.5", "192.168.1.10", "172.16.0.1", "169.254.169.254", "::1", "fe80::1"} {
		if domainOnly.CheckResolvedIP(net.ParseIP(addr)) {
			t.Errorf("non-public IP %s must be rejected without explicit CIDR allow", addr)
		}
	}
	if !domainOnly.CheckResolvedIP(net.ParseIP("93.184.216.34")) {
		t.Error("public IP should be allowed for domain-scoped policy")
	}

	withLoopbackAllow, err := NewScopeEnforcer([]ScopeRule{
		{RuleID: "allow-domain", Effect: EffectAllow, MatchType: MatchDomainWildcard, Pattern: "localhost"},
		{RuleID: "allow-loopback", Effect: EffectAllow, MatchType: MatchCIDR, Pattern: "127.0.0.1/32"},
		{RuleID: "deny-metadata", Effect: EffectDeny, MatchType: MatchCIDR, Pattern: "169.254.169.254/32"},
	})
	if err != nil {
		t.Fatalf("compile: %v", err)
	}
	if !withLoopbackAllow.CheckResolvedIP(net.ParseIP("127.0.0.1")) {
		t.Error("explicitly allowed loopback CIDR should pass")
	}
	if withLoopbackAllow.CheckResolvedIP(net.ParseIP("10.0.0.5")) {
		t.Error("other private IP must still be rejected")
	}
	if withLoopbackAllow.CheckResolvedIP(net.ParseIP("169.254.169.254")) {
		t.Error("metadata IP must stay denied")
	}
}

func TestDialControlBlocksPrivateResolvedIP(t *testing.T) {
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatalf("listen: %v", err)
	}
	defer func() { _ = listener.Close() }()
	go func() {
		for {
			conn, acceptErr := listener.Accept()
			if acceptErr != nil {
				return
			}
			_ = conn.Close()
		}
	}()

	domainOnly, err := NewScopeEnforcer([]ScopeRule{
		{RuleID: "allow-localhost", Effect: EffectAllow, MatchType: MatchDomainWildcard, Pattern: "localhost"},
	})
	if err != nil {
		t.Fatalf("compile: %v", err)
	}
	// Even though "localhost" is allowed by a domain rule, the resolved
	// loopback IP is rejected at dial time (DNS rebinding / SSRF defense).
	dialer := &net.Dialer{Control: domainOnly.DialControl()}
	conn, dialErr := dialer.Dial("tcp", listener.Addr().String())
	if conn != nil {
		_ = conn.Close()
	}
	if dialErr == nil || !errors.Is(dialErr, ErrOutOfScope) {
		t.Fatalf("dial should fail with ErrOutOfScope, got %v", dialErr)
	}
	if err := domainOnly.CheckDialAddress("169.254.169.254:80"); !errors.Is(err, ErrOutOfScope) {
		t.Fatalf("metadata IP must be out of scope, got %v", err)
	}

	// With an explicit ALLOW CIDR the same dial succeeds.
	allowed, err := NewScopeEnforcer([]ScopeRule{
		{RuleID: "allow-loopback", Effect: EffectAllow, MatchType: MatchCIDR, Pattern: "127.0.0.1/32"},
	})
	if err != nil {
		t.Fatalf("compile: %v", err)
	}
	okDialer := &net.Dialer{Control: allowed.DialControl()}
	conn, dialErr = okDialer.Dial("tcp", listener.Addr().String())
	if dialErr != nil {
		t.Fatalf("dial with explicit CIDR allow failed: %v", dialErr)
	}
	_ = conn.Close()
}

func TestOperationGuardReadOnly(t *testing.T) {
	guard, err := NewOperationGuard(Policy{
		OperationMode: ModeReadOnly,
		SafetyPolicy: SafetyPolicy{
			ReadOnlyAllowlistPaths: []string{"/api/v1/auth/login", "/api/v1/auth/*"},
		},
	})
	if err != nil {
		t.Fatalf("new guard: %v", err)
	}

	cases := []struct {
		name        string
		method      string
		path        string
		body        string
		contentType string
		wantOK      bool
		wantReason  string
	}{
		{"get ok", "GET", "/api/v1/assets", "", "", true, ""},
		{"head ok", "HEAD", "/", "", "", true, ""},
		{"post blocked", "POST", "/api/v1/orders", `{"a":1}`, "application/json", false, ReasonReadOnly},
		{"put blocked", "PUT", "/api/v1/orders/1", "", "", false, ReasonReadOnly},
		{"patch blocked", "PATCH", "/api/v1/orders/1", "", "", false, ReasonReadOnly},
		{"delete blocked", "DELETE", "/api/v1/orders/1", "", "", false, ReasonReadOnly},
		{"post allowlisted exact", "POST", "/api/v1/auth/login", `{"email":"a"}`, "application/json", true, ""},
		{"post allowlisted wildcard", "POST", "/api/v1/auth/refresh", "", "", true, ""},
		{"post non-allowlisted path", "POST", "/api/v1/users", "", "", false, ReasonReadOnly},
		{"graphql json mutation blocked", "POST", "/graphql", `{"query":"mutation { deleteUser(id:1) }"}`, "application/json", false, ReasonReadOnly},
		{"graphql POST query also blocked in read-only", "POST", "/graphql", `{"query":"query { me { id } }"}`, "application/json", false, ReasonReadOnly},
		{"graphql raw mutation blocked", "POST", "/graphql", "mutation DeleteAll { deleteAll }", "application/graphql", false, ReasonReadOnly},
		{"graphql named mutation blocked", "POST", "/graphql", `{"query":"  mutation M($id: ID!) { x }"}`, "application/json", false, ReasonReadOnly},
		{"graphql GET query allowed", "GET", "/graphql", `{"query":"query { me }"}`, "application/json", true, ""},
		{"graphql GET mutation blocked", "GET", "/graphql", `{"query":"mutation { wipe }"}`, "application/json", false, ReasonReadOnly},
		{"graphql shorthand GET allowed", "GET", "/graphql", `{"query":"{ me }"}`, "application/json", true, ""},
		{"json text containing mutation word still POST-blocked", "POST", "/api/v1/notes", `{"text":"mutation testing"}`, "application/json", false, ReasonReadOnly},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			reason, ok := guard.Check(tc.method, tc.path, "https://target.example.com"+tc.path, []byte(tc.body), tc.contentType)
			if ok != tc.wantOK || reason != tc.wantReason {
				t.Errorf("Check() = (%q, %v), want (%q, %v)", reason, ok, tc.wantReason, tc.wantOK)
			}
		})
	}
}

func TestOperationGuardActiveVerify(t *testing.T) {
	guard, err := NewOperationGuard(Policy{
		OperationMode: ModeActiveVerify,
		SafetyPolicy: SafetyPolicy{
			BlockedRequestPatterns: []string{`(?i)bulk[-_]delete`},
			AllowedHTTPMethods:     []string{"GET", "POST", "PUT"},
		},
	})
	if err != nil {
		t.Fatalf("new guard: %v", err)
	}
	if reason, ok := guard.Check("POST", "/api/v1/orders", "https://t.example.com/api/v1/orders", []byte(`{"name":"x"}`), "application/json"); !ok {
		t.Errorf("normal verify POST should pass, got %s", reason)
	}
	for _, body := range []string{"DROP TABLE users", "drop table accounts;", "TRUNCATE TABLE orders"} {
		if reason, ok := guard.Check("POST", "/api/v1/q", "https://t.example.com/api/v1/q", []byte(body), "application/json"); ok || reason != ReasonDestructive {
			t.Errorf("destructive body %q should be blocked, got (%q,%v)", body, reason, ok)
		}
	}
	if reason, ok := guard.Check("POST", "/api/v1/bulk-delete", "https://t.example.com/api/v1/bulk-delete", nil, ""); ok || reason != ReasonDestructive {
		t.Errorf("custom blocked pattern should block, got (%q,%v)", reason, ok)
	}
	if reason, ok := guard.Check("PATCH", "/x", "https://t.example.com/x", nil, ""); ok || reason != ReasonPolicyDenied {
		t.Errorf("method outside AllowedHTTPMethods should be POLICY_BLOCKED, got (%q,%v)", reason, ok)
	}
}

func TestOperationGuardRejectsInvalidConfig(t *testing.T) {
	if _, err := NewOperationGuard(Policy{OperationMode: "YOLO"}); err == nil {
		t.Error("invalid mode must error")
	}
	if _, err := NewOperationGuard(Policy{OperationMode: ModeActiveVerify, SafetyPolicy: SafetyPolicy{BlockedRequestPatterns: []string{"(["}}}); err == nil {
		t.Error("invalid regex must error")
	}
}

func TestCertificateAuthorityIssueCacheAndPersist(t *testing.T) {
	dir := t.TempDir()
	ca, err := LoadOrCreateCA(dir)
	if err != nil {
		t.Fatalf("load or create CA: %v", err)
	}
	leaf, err := ca.LeafCertificate("api.example.com")
	if err != nil || leaf == nil {
		t.Fatalf("leaf cert: %v", err)
	}
	if len(leaf.Certificate) == 0 || leaf.PrivateKey == nil {
		t.Fatal("leaf certificate is incomplete")
	}
	again, err := ca.LeafCertificate("api.example.com")
	if err != nil || again != leaf {
		t.Error("leaf certificate should be served from LRU cache")
	}
	if ca.LeafCacheLen() != 1 {
		t.Errorf("cache size = %d, want 1", ca.LeafCacheLen())
	}
	// IP hosts get IP SAN certificates.
	if _, err := ca.LeafCertificate("127.0.0.1"); err != nil {
		t.Fatalf("IP leaf cert: %v", err)
	}
	// Cache eviction keeps the cache bounded.
	for i := 0; i < leafCacheLimit+10; i++ {
		if _, err := ca.LeafCertificate(strings.Repeat("a", 3) + "." + strings.Repeat("b", i%20+1) + ".example.com"); err != nil {
			t.Fatalf("issue leaf %d: %v", i, err)
		}
	}
	if ca.LeafCacheLen() > leafCacheLimit {
		t.Errorf("leaf cache grew to %d, want <= %d", ca.LeafCacheLen(), leafCacheLimit)
	}
	// CA is persisted and reloads identically.
	reloaded, err := LoadOrCreateCA(dir)
	if err != nil {
		t.Fatalf("reload CA: %v", err)
	}
	if string(reloaded.CertPEM) != string(ca.CertPEM) {
		t.Error("reloaded CA cert differs from original")
	}
	caFile := filepath.Join(dir, "exported-ca.pem")
	if err := ca.WriteCAFile(caFile); err != nil {
		t.Fatalf("write CA file: %v", err)
	}
	if data, err := os.ReadFile(caFile); err != nil || string(data) != string(ca.CertPEM) {
		t.Error("WriteCAFile content mismatch")
	}
}

func TestEvidenceCapsuleGzipAndTruncation(t *testing.T) {
	reqDump := DumpRequest(http.MethodPost, "/api/orders", "api.example.com", http.Header{"X-Test": []string{"1"}}, []byte(`{"a":1}`))
	respDump := DumpResponse(http.StatusOK, http.Header{"Content-Type": []string{"application/json"}}, []byte(`{"ok":true}`))
	capsule := BuildEvidenceCapsule("eng-1", reqDump, respDump, 10*1024*1024)
	if capsule.EvidenceID == "" || capsule.ContentType != EvidenceContentType {
		t.Fatal("capsule metadata missing")
	}
	decoded := gunzip(t, capsule.Data)
	if !strings.Contains(decoded, "POST /api/orders HTTP/1.1") || !strings.Contains(decoded, `{"ok":true}`) {
		t.Errorf("decoded evidence missing request/response: %q", decoded)
	}
	if sha256Hex(capsule.Data) != capsule.SHA256 {
		t.Error("capsule sha256 mismatch")
	}
	second := BuildEvidenceCapsule("eng-1", reqDump, respDump, 10*1024*1024)
	if second.EvidenceID == capsule.EvidenceID || second.Data == nil {
		t.Error("capsule should get a fresh evidence id")
	}

	truncated := BuildEvidenceCapsule("eng-1", reqDump, []byte(strings.Repeat("A", 5000)), 128)
	inner := gunzip(t, truncated.Data)
	if !strings.Contains(inner, "[TRUNCATED]") {
		t.Error("oversized capsule must be truncated and marked")
	}
	if len(inner) > 128+len("\r\n[TRUNCATED]\r\n")+16 {
		t.Errorf("truncated evidence too large: %d", len(inner))
	}
}
