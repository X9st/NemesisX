package gateway

import (
	"net/http"
	"testing"
	"time"
)

func TestCircuitBreakersRateLimit(t *testing.T) {
	cb := NewCircuitBreakers()
	policy := SafetyPolicy{MaxQPS: 1, BreakerErrorRateThreshold: 0.3, BreakerWindowSeconds: 10}

	allowed, reason := cb.Allow("eng-rate", "api.example.com", policy)
	if !allowed || reason != "" {
		t.Fatalf("first request should pass, got (%v, %q)", allowed, reason)
	}
	allowed, reason = cb.Allow("eng-rate", "api.example.com", policy)
	if allowed || reason != ReasonRateLimited {
		t.Fatalf("second immediate request should be rate limited, got (%v, %q)", allowed, reason)
	}
	// Separate engagement / host has an independent bucket.
	if ok, _ := cb.Allow("eng-other", "api.example.com", policy); !ok {
		t.Error("rate limit must be scoped per engagement")
	}
}

func TestCircuitBreakersOpenOnFailureRatio(t *testing.T) {
	cb := NewCircuitBreakers()
	policy := SafetyPolicy{MaxQPS: 1000, BreakerErrorRateThreshold: 0.3, BreakerWindowSeconds: 10}
	eng, host := "eng-cb", "flaky.example.com"

	openedCount := 0
	for i := 0; i < 5; i++ {
		if ok, reason := cb.Allow(eng, host, policy); !ok {
			t.Fatalf("request %d unexpectedly blocked: %s", i, reason)
		}
		if cb.Record(eng, host, true) {
			openedCount++
		}
	}
	if openedCount != 1 {
		t.Fatalf("breaker should open exactly once after 5 failures, opened=%d", openedCount)
	}
	if !cb.CircuitOpen(eng, host) {
		t.Error("circuit should be open")
	}
	if ok, reason := cb.Allow(eng, host, policy); ok || reason != ReasonCircuitOpen {
		t.Errorf("request while open must be blocked with CIRCUIT_OPEN, got (%v, %q)", ok, reason)
	}
	// Another host is unaffected.
	if ok, _ := cb.Allow(eng, "healthy.example.com", policy); !ok {
		t.Error("breaker state must be per target host")
	}
}

func TestCircuitBreakersStayClosedBelowThreshold(t *testing.T) {
	cb := NewCircuitBreakers()
	policy := SafetyPolicy{MaxQPS: 1000, BreakerErrorRateThreshold: 0.3, BreakerWindowSeconds: 10}
	eng, host := "eng-ok", "mostly-ok.example.com"

	for i := 0; i < 4; i++ {
		cb.Allow(eng, host, policy)
		if cb.Record(eng, host, false) {
			t.Fatal("successes must not open the circuit")
		}
	}
	cb.Allow(eng, host, policy)
	if cb.Record(eng, host, true) { // 1/5 = 0.2 <= 0.3
		t.Fatal("ratio 0.2 should not open the circuit")
	}
	if cb.CircuitOpen(eng, host) {
		t.Error("circuit should stay closed")
	}
}

func TestDetectWAFVendors(t *testing.T) {
	cases := []struct {
		name    string
		status  int
		headers http.Header
		body    string
		want    string
	}{
		{"cloudflare header", 403, http.Header{"Server": []string{"cloudflare"}, "Cf-Ray": []string{"8abc-SJC"}}, "", "cloudflare"},
		{"cloudflare body", 503, http.Header{}, "Just a moment... Attention Required! | Cloudflare", "cloudflare"},
		{"aws waf", 403, http.Header{}, "Request blocked. AWS WAF rules triggered", "aws-waf"},
		{"aliyun waf", 405, http.Header{}, `<html>errors.aliyun.com waf拦截</html>`, "aliyun-waf"},
		{"modsecurity", 406, http.Header{"Server": []string{"Apache/2.4 mod_security"}}, "ModSecurity blocked", "modsecurity"},
		{"imperva", 403, http.Header{}, `<script src="/_Incapsula_Resource"></script>`, "imperva"},
		{"akamai", 403, http.Header{"Server": []string{"AkamaiGHost"}}, "Access Denied Reference #18.abc", "akamai"},
		{"f5 asm", 403, http.Header{}, "The requested URL was rejected. Support ID: 123", "f5-asm"},
		{"generic challenge", 429, http.Header{}, "<div class='challenge-platform'>captcha</div>", "generic-challenge"},
		{"success status ignored", 200, http.Header{"Server": []string{"cloudflare"}}, "Just a moment...", ""},
		{"normal error page", 404, http.Header{}, "Not Found", ""},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if got := DetectWAF(tc.status, tc.headers, []byte(tc.body)); got != tc.want {
				t.Errorf("DetectWAF() = %q, want %q", got, tc.want)
			}
		})
	}
}

func TestWAFSentinelThresholdAndCooldown(t *testing.T) {
	sentinel := NewWAFSentinel()
	fakeNow := time.Date(2026, 12, 18, 12, 0, 0, 0, time.UTC)
	sentinel.now = func() time.Time { return fakeNow }
	headers := http.Header{"Server": []string{"cloudflare"}, "Cf-Ray": []string{"abc"}}

	vendor, alert := sentinel.Inspect("eng-1", "target.example.com", 403, headers, []byte("blocked"))
	if vendor != "cloudflare" || alert != nil {
		t.Fatalf("first detection should not alert yet, vendor=%q alert=%v", vendor, alert)
	}
	vendor, alert = sentinel.Inspect("eng-1", "target.example.com", 403, headers, []byte("blocked"))
	if vendor != "cloudflare" || alert == nil {
		t.Fatalf("second detection should alert, vendor=%q alert=%v", vendor, alert)
	}
	if alert.Type != AlertWAFDetected || alert.Host != "target.example.com" || alert.EngagementID != "eng-1" {
		t.Errorf("unexpected alert payload: %+v", alert)
	}
	fakeNow = fakeNow.Add(time.Second)
	if _, alert = sentinel.Inspect("eng-1", "target.example.com", 403, headers, []byte("blocked")); alert != nil {
		t.Error("alert should be throttled during cooldown")
	}
	// Cooldown expiry allows a new alert after another two detections.
	fakeNow = fakeNow.Add(31 * time.Second)
	if _, alert = sentinel.Inspect("eng-1", "target.example.com", 403, headers, []byte("blocked")); alert != nil {
		t.Error("single detection after cooldown should not alert yet")
	}
	if _, alert = sentinel.Inspect("eng-1", "target.example.com", 403, headers, []byte("blocked")); alert == nil {
		t.Error("second detection after cooldown should alert again")
	}
}
