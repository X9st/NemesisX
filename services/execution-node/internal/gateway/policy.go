package gateway

import (
	"crypto/tls"
	"net"
	"net/http"
	"strings"
	"sync"
	"time"
)

type compiledPolicy struct {
	policy    Policy
	scope     *ScopeEnforcer
	guard     *OperationGuard
	transport *http.Transport
}

// PolicyStore holds compiled policies keyed by engagement id.
type PolicyStore struct {
	mu       sync.RWMutex
	policies map[string]*compiledPolicy
}

// NewPolicyStore returns an empty policy store (fail-closed until synced).
func NewPolicyStore() *PolicyStore {
	return &PolicyStore{policies: make(map[string]*compiledPolicy)}
}

// Sync compiles and installs a policy snapshot for one engagement. Requests
// without an explicit engagement id never fall back to another engagement's
// policy; they fail closed instead.
func (s *PolicyStore) Sync(policy Policy) error {
	normalized := policy.Normalized()
	if normalized.EngagementID == "" {
		return &PolicyError{Message: "engagement_id is required"}
	}
	scope, err := NewScopeEnforcer(normalized.ScopeRules)
	if err != nil {
		return err
	}
	guard, err := NewOperationGuard(normalized)
	if err != nil {
		return err
	}
	compiled := &compiledPolicy{
		policy:    normalized,
		scope:     scope,
		guard:     guard,
		transport: newUpstreamTransport(scope),
	}

	s.mu.Lock()
	old := s.policies[normalized.EngagementID]
	s.policies[normalized.EngagementID] = compiled
	s.mu.Unlock()

	if old != nil {
		old.transport.CloseIdleConnections()
	}
	return nil
}

// PolicyError signals an invalid policy snapshot.
type PolicyError struct{ Message string }

func (e *PolicyError) Error() string { return "invalid policy: " + e.Message }

// Resolve returns the compiled policy for an explicit engagement id. Missing
// ids fail closed so concurrent engagements can never share a policy.
func (s *PolicyStore) Resolve(engagementID string) (*compiledPolicy, bool) {
	if strings.TrimSpace(engagementID) == "" {
		return nil, false
	}
	s.mu.RLock()
	defer s.mu.RUnlock()
	p, ok := s.policies[strings.TrimSpace(engagementID)]
	return p, ok
}

// GetPolicy returns the raw snapshot for an engagement.
func (s *PolicyStore) GetPolicy(engagementID string) (Policy, bool) {
	p, ok := s.Resolve(engagementID)
	if !ok {
		return Policy{}, false
	}
	return p.policy, true
}

// newUpstreamTransport builds an HTTP transport whose dialer performs the
// resolved-IP scope check at the syscall boundary (DNS rebinding defense).
func newUpstreamTransport(scope *ScopeEnforcer) *http.Transport {
	dialer := &net.Dialer{
		Timeout:   10 * time.Second,
		KeepAlive: 30 * time.Second,
		Control:   scope.DialControl(),
	}
	return &http.Transport{
		Proxy:               nil,
		DialContext:         dialer.DialContext,
		TLSHandshakeTimeout: 10 * time.Second,
		// Targets are arbitrary pentest assets that frequently use
		// self-signed or mismatched certificates; the gateway is the MITM.
		TLSClientConfig:    &tls.Config{InsecureSkipVerify: true, MinVersion: tls.VersionTLS12}, //nolint:gosec
		ForceAttemptHTTP2:  false,
		MaxIdleConns:       32,
		IdleConnTimeout:    30 * time.Second,
		DisableCompression: true,
	}
}
