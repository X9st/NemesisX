// Package gateway implements the Deterministic Safety Gateway: an HTTPS MITM
// proxy that enforces scope, operation mode, rate limits/circuit breaking and
// WAF awareness entirely in deterministic Go code.
package gateway

import (
	"crypto/rand"
	"encoding/hex"
	"fmt"
	"time"
)

// Operation modes for an engagement (docs/04 §3.2).
const (
	ModeReadOnly     = "READ_ONLY"
	ModeActiveVerify = "ACTIVE_VERIFY"
)

// Scope rule effects (DENY always wins over ALLOW).
const (
	EffectAllow = "ALLOW"
	EffectDeny  = "DENY"
)

// Scope rule match types.
const (
	MatchCIDR           = "CIDR"
	MatchDomainWildcard = "DOMAIN_WILDCARD"
	MatchURLRegex       = "URL_REGEX"
	MatchPortRange      = "PORT_RANGE"
)

// Block reasons surfaced in X-Nemesis-Block-Reason and telemetry.
const (
	ReasonOutOfScope   = "OUT_OF_SCOPE"
	ReasonReadOnly     = "READ_ONLY_BLOCKED"
	ReasonDestructive  = "DESTRUCTIVE_BLOCKED"
	ReasonCircuitOpen  = "CIRCUIT_OPEN"
	ReasonRateLimited  = "RATE_LIMITED"
	ReasonNoPolicy     = "NO_POLICY"
	ReasonPolicyDenied = "POLICY_BLOCKED"
)

// Gateway alert types sent to the control plane.
const (
	AlertTargetDegraded = "TARGET_DEGRADED"
	AlertWAFDetected    = "WAF_DETECTED"
)

// ScopeRule mirrors a scope rule pushed via SyncPolicyCommand.
type ScopeRule struct {
	RuleID    string
	Effect    string
	MatchType string
	Pattern   string
	Priority  int
}

// SafetyPolicy carries runtime limits for an engagement.
type SafetyPolicy struct {
	MaxQPS                    float64
	BreakerErrorRateThreshold float64
	BreakerWindowSeconds      int
	AllowedHTTPMethods        []string
	ReadOnlyAllowlistPaths    []string
	BlockedRequestPatterns    []string
	MaxEvidenceBodyBytes      int64
}

// Policy is the full gateway policy snapshot for one engagement.
type Policy struct {
	EngagementID  string
	OperationMode string
	ScopeRules    []ScopeRule
	SafetyPolicy  SafetyPolicy
	PolicyVersion int64
}

// Normalized returns a copy with defaults applied.
func (p Policy) Normalized() Policy {
	out := p
	if out.OperationMode == "" {
		out.OperationMode = ModeReadOnly
	}
	sp := out.SafetyPolicy
	if sp.MaxQPS <= 0 {
		sp.MaxQPS = 10
	}
	if sp.BreakerErrorRateThreshold <= 0 {
		sp.BreakerErrorRateThreshold = 0.3
	}
	if sp.BreakerWindowSeconds <= 0 {
		sp.BreakerWindowSeconds = 10
	}
	if sp.MaxEvidenceBodyBytes <= 0 {
		sp.MaxEvidenceBodyBytes = 10 * 1024 * 1024
	}
	out.SafetyPolicy = sp
	return out
}

// TrafficRecord is the telemetry summary for one request through the gateway.
type TrafficRecord struct {
	EngagementID     string
	CheckpointNodeID string
	Method           string
	URL              string
	StatusCode       int
	LatencyMs        int64
	ResponseBytes    int64
	BlockReason      string
	EvidenceSHA256   string
}

// GatewayAlert is a control-plane-bound alert (circuit breaker / WAF).
type GatewayAlert struct {
	Type             string
	EngagementID     string
	Host             string
	Detail           string
	MetricValue      float64
	CheckpointNodeID string
	Timestamp        time.Time
}

// EvidenceCapsule is a gzip-compressed raw HTTP exchange ready for upload.
type EvidenceCapsule struct {
	EngagementID string
	EvidenceID   string
	ContentType  string
	Data         []byte
	SHA256       string
}

// Sink receives telemetry, alerts and evidence from the gateway.
// Implementations must be safe for concurrent calls.
type Sink interface {
	OnTraffic(records []TrafficRecord)
	OnAlert(alert GatewayAlert)
	OnEvidence(capsule EvidenceCapsule) error
}

// newID returns a random RFC 4122 version 4 UUID string.
func newID() string {
	var b [16]byte
	_, _ = rand.Read(b[:])
	b[6] = (b[6] & 0x0f) | 0x40
	b[8] = (b[8] & 0x3f) | 0x80
	h := hex.EncodeToString(b[:])
	return fmt.Sprintf("%s-%s-%s-%s-%s", h[0:8], h[8:12], h[12:16], h[16:20], h[20:32])
}

// ParsePortRange parses "443", "8000-9000" or "80,443".
func parsePortRange(pattern string) ([][2]int, error) {
	var ranges [][2]int
	if pattern == "" {
		return nil, fmt.Errorf("empty port range")
	}
	parts := splitComma(pattern)
	for _, part := range parts {
		var lo, hi int
		if n, err := fmt.Sscanf(part, "%d-%d", &lo, &hi); err == nil && n == 2 {
			if lo < 0 || hi > 65535 || lo > hi {
				return nil, fmt.Errorf("invalid port range %q", part)
			}
			ranges = append(ranges, [2]int{lo, hi})
			continue
		}
		if _, err := fmt.Sscanf(part, "%d", &lo); err != nil {
			return nil, fmt.Errorf("invalid port %q", part)
		}
		if lo < 0 || lo > 65535 {
			return nil, fmt.Errorf("invalid port %q", part)
		}
		ranges = append(ranges, [2]int{lo, lo})
	}
	return ranges, nil
}

func splitComma(s string) []string {
	var out []string
	start := 0
	for i := 0; i <= len(s); i++ {
		if i == len(s) || s[i] == ',' {
			part := trimSpaces(s[start:i])
			if part != "" {
				out = append(out, part)
			}
			start = i + 1
		}
	}
	return out
}

func trimSpaces(s string) string {
	for len(s) > 0 && (s[0] == ' ' || s[0] == '\t') {
		s = s[1:]
	}
	for len(s) > 0 && (s[len(s)-1] == ' ' || s[len(s)-1] == '\t') {
		s = s[:len(s)-1]
	}
	return s
}
