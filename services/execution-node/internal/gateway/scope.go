package gateway

import (
	"errors"
	"fmt"
	"net"
	"regexp"
	"strings"
	"syscall"
)

// ErrOutOfScope is returned by the dial-time control hook when the resolved
// IP violates scope rules; callers map it to a 403 OUT_OF_SCOPE response.
var ErrOutOfScope = errors.New("out of scope")

type compiledRule struct {
	rule   ScopeRule
	ipNet  *net.IPNet
	re     *regexp.Regexp
	ports  [][2]int
	domain string
}

// ScopeEnforcer evaluates scope rules. DENY always wins over ALLOW and the
// default (no ALLOW match) is deny. Resolved IPs are re-checked during dial so
// a DNS-rebinding answer cannot reach private / metadata addresses.
type ScopeEnforcer struct {
	allow []compiledRule
	deny  []compiledRule
}

// NewScopeEnforcer compiles scope rules (invalid patterns return an error).
func NewScopeEnforcer(rules []ScopeRule) (*ScopeEnforcer, error) {
	enforcer := &ScopeEnforcer{}
	for _, r := range rules {
		compiled, err := compileRule(r)
		if err != nil {
			return nil, err
		}
		switch strings.ToUpper(strings.TrimSpace(r.Effect)) {
		case EffectAllow:
			enforcer.allow = append(enforcer.allow, compiled)
		case EffectDeny:
			enforcer.deny = append(enforcer.deny, compiled)
		default:
			return nil, fmt.Errorf("scope rule %q: invalid effect %q", r.RuleID, r.Effect)
		}
	}
	return enforcer, nil
}

func compileRule(r ScopeRule) (compiledRule, error) {
	pattern := strings.TrimSpace(r.Pattern)
	if pattern == "" {
		return compiledRule{}, fmt.Errorf("scope rule %q: empty pattern", r.RuleID)
	}
	switch strings.ToUpper(strings.TrimSpace(r.MatchType)) {
	case MatchCIDR:
		_, ipNet, err := net.ParseCIDR(pattern)
		if err != nil {
			return compiledRule{}, fmt.Errorf("scope rule %q: invalid CIDR %q", r.RuleID, pattern)
		}
		return compiledRule{rule: r, ipNet: ipNet}, nil
	case MatchDomainWildcard:
		return compiledRule{rule: r, domain: strings.ToLower(strings.TrimSuffix(pattern, "."))}, nil
	case MatchURLRegex:
		re, err := regexp.Compile(pattern)
		if err != nil {
			return compiledRule{}, fmt.Errorf("scope rule %q: invalid regex %q", r.RuleID, pattern)
		}
		return compiledRule{rule: r, re: re}, nil
	case MatchPortRange:
		ports, err := parsePortRange(pattern)
		if err != nil {
			return compiledRule{}, fmt.Errorf("scope rule %q: %w", r.RuleID, err)
		}
		return compiledRule{rule: r, ports: ports}, nil
	default:
		return compiledRule{}, fmt.Errorf("scope rule %q: invalid match type %q", r.RuleID, r.MatchType)
	}
}

// MatchDomain tests host against a domain pattern ("example.com",
// "*.example.com" or "*"). Wildcards match one or more subdomain labels.
func MatchDomain(pattern, host string) bool {
	p := strings.ToLower(strings.TrimSuffix(strings.TrimSpace(pattern), "."))
	h := strings.ToLower(strings.TrimSuffix(strings.TrimSpace(host), "."))
	if p == "" || h == "" {
		return false
	}
	if p == "*" {
		return true
	}
	if strings.HasPrefix(p, "*.") {
		suffix := p[1:]
		return len(h) > len(suffix) && strings.HasSuffix(h, suffix)
	}
	return h == p
}

func (r compiledRule) matchesRequest(host string, port int, fullURL string) bool {
	switch strings.ToUpper(strings.TrimSpace(r.rule.MatchType)) {
	case MatchCIDR:
		ip := net.ParseIP(strings.Trim(host, "[]"))
		return ip != nil && r.ipNet.Contains(ip)
	case MatchDomainWildcard:
		return MatchDomain(r.domain, host)
	case MatchURLRegex:
		return r.re.MatchString(fullURL)
	case MatchPortRange:
		for _, span := range r.ports {
			if port >= span[0] && port <= span[1] {
				return true
			}
		}
	}
	return false
}

// Authorize checks a request host/port/url against the allow/deny lists.
func (e *ScopeEnforcer) Authorize(host string, port int, fullURL string) bool {
	for _, r := range e.deny {
		if r.matchesRequest(host, port, fullURL) {
			return false
		}
	}
	if len(e.allow) == 0 {
		return false
	}
	for _, r := range e.allow {
		if r.matchesRequest(host, port, fullURL) {
			return true
		}
	}
	return false
}

// CheckResolvedIP validates an IP resolved at dial time:
//   - any DENY CIDR match rejects;
//   - loopback / private / link-local / metadata / multicast IPs are rejected
//     unless an ALLOW CIDR rule explicitly covers them;
//   - public IPs are allowed (request-level Authorize already passed).
func (e *ScopeEnforcer) CheckResolvedIP(ip net.IP) bool {
	if ip == nil {
		return false
	}
	for _, r := range e.deny {
		if strings.EqualFold(r.rule.MatchType, MatchCIDR) && r.ipNet.Contains(ip) {
			return false
		}
	}
	if isNonPublicIP(ip) {
		for _, r := range e.allow {
			if strings.EqualFold(r.rule.MatchType, MatchCIDR) && r.ipNet.Contains(ip) {
				return true
			}
		}
		return false
	}
	return true
}

// DialControl returns a net.Dialer.Control hook that validates the resolved
// IP address right before the TCP connect syscall (DNS rebinding defense).
func (e *ScopeEnforcer) DialControl() func(network, address string, conn syscall.RawConn) error {
	return func(_ string, address string, _ syscall.RawConn) error {
		host, _, err := net.SplitHostPort(address)
		if err != nil {
			return fmt.Errorf("%w: malformed dial address %q", ErrOutOfScope, address)
		}
		ip := net.ParseIP(host)
		if ip == nil {
			return fmt.Errorf("%w: unresolved dial address %q", ErrOutOfScope, address)
		}
		if !e.CheckResolvedIP(ip) {
			return fmt.Errorf("%w: resolved ip %s is not permitted", ErrOutOfScope, ip.String())
		}
		return nil
	}
}

// CheckDialAddress is a convenience wrapper around CheckResolvedIP for tests
// and callers that only have a host:port string.
func (e *ScopeEnforcer) CheckDialAddress(address string) error {
	host, _, err := net.SplitHostPort(address)
	if err != nil {
		return fmt.Errorf("%w: %v", ErrOutOfScope, err)
	}
	ip := net.ParseIP(host)
	if ip == nil || !e.CheckResolvedIP(ip) {
		return fmt.Errorf("%w: resolved ip %s is not permitted", ErrOutOfScope, host)
	}
	return nil
}

func isNonPublicIP(ip net.IP) bool {
	return ip.IsLoopback() || ip.IsPrivate() || ip.IsUnspecified() ||
		ip.IsLinkLocalUnicast() || ip.IsLinkLocalMulticast() ||
		ip.IsInterfaceLocalMulticast() || ip.IsMulticast()
}
