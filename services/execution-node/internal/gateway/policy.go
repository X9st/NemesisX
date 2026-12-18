package gateway

import (
	"crypto/tls"
	"net"
	"net/http"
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
	mu        sync.RWMutex
	policies  map[string]*compiledPolicy
	defaultID string
}

// NewPolicyStore returns an empty policy store (fail-closed until synced).
func NewPolicyStore() *PolicyStore {
	return &PolicyStore{policies: make(map[string]*compiledPolicy)}
}

// Sync compiles and installs a policy snapshot for an engagement. The most
// recently synced policy also becomes the default for requests that do not
// carry an engagement id header.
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
	s.defaultID = normalized.EngagementID
	s.mu.Unlock()

	if old != nil {
		old.transport.CloseIdleConnections()
	}
	return nil
}

// PolicyError signals an invalid policy snapshot.
type PolicyError struct{ Message string }

func (e *PolicyError) Error() string { return "invalid policy: " + e.Message }

// Resolve returns the compiled policy for engagementID, or the default policy
// when engagementID is empty.
func (s *PolicyStore) Resolve(engagementID string) (*compiledPolicy, bool) {
	s.mu.RLock()
	defer s.mu.RUnlock()
	if engagementID != "" {
		p, ok := s.policies[engagementID]
		return p, ok
	}
	if s.defaultID == "" {
		return nil, false
	}
	p, ok := s.policies[s.defaultID]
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
