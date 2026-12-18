package gateway

import (
	"bytes"
	"encoding/json"
	"fmt"
	"path"
	"regexp"
	"strings"
)

// OperationGuard enforces READ_ONLY / ACTIVE_VERIFY request restrictions.
type OperationGuard struct {
	mode           string
	allowlist      []string
	allowedMethods map[string]struct{}
	blocked        []*regexp.Regexp
}

var defaultDestructivePatterns = []string{
	`(?i)\bdrop\s+table\b`,
	`(?i)\btruncate\s+table\b`,
}

// NewOperationGuard compiles a guard from an engagement policy.
func NewOperationGuard(policy Policy) (*OperationGuard, error) {
	mode := strings.ToUpper(strings.TrimSpace(policy.OperationMode))
	if mode == "" {
		mode = ModeReadOnly
	}
	if mode != ModeReadOnly && mode != ModeActiveVerify {
		return nil, fmt.Errorf("invalid operation mode %q", policy.OperationMode)
	}
	guard := &OperationGuard{
		mode:           mode,
		allowlist:      append([]string(nil), policy.SafetyPolicy.ReadOnlyAllowlistPaths...),
		allowedMethods: map[string]struct{}{},
	}
	for _, m := range policy.SafetyPolicy.AllowedHTTPMethods {
		if trimmed := strings.ToUpper(strings.TrimSpace(m)); trimmed != "" {
			guard.allowedMethods[trimmed] = struct{}{}
		}
	}
	patterns := append([]string(nil), defaultDestructivePatterns...)
	patterns = append(patterns, policy.SafetyPolicy.BlockedRequestPatterns...)
	for _, p := range patterns {
		re, err := regexp.Compile(p)
		if err != nil {
			return nil, fmt.Errorf("invalid blocked_request_pattern %q: %w", p, err)
		}
		guard.blocked = append(guard.blocked, re)
	}
	return guard, nil
}

// Check returns ("", true) when the request is permitted, otherwise the block
// reason and false.
func (g *OperationGuard) Check(method, reqPath, fullURL string, body []byte, contentType string) (string, bool) {
	method = strings.ToUpper(method)

	if g.mode == ModeReadOnly {
		if g.pathAllowlisted(reqPath) {
			return "", true
		}
		if isWriteMethod(method) {
			return ReasonReadOnly, false
		}
		if len(body) > 0 && isMutationQuery(graphQLQuery(body)) {
			return ReasonReadOnly, false
		}
		return "", true
	}

	// ACTIVE_VERIFY mode.
	if len(g.allowedMethods) > 0 {
		if _, ok := g.allowedMethods[method]; !ok {
			return ReasonPolicyDenied, false
		}
	}
	haystack := method + " " + fullURL + "\n" + string(body)
	for _, re := range g.blocked {
		if re.MatchString(haystack) {
			return ReasonDestructive, false
		}
	}
	return "", true
}

func isWriteMethod(method string) bool {
	switch method {
	case "POST", "PUT", "DELETE", "PATCH":
		return true
	default:
		return false
	}
}

func (g *OperationGuard) pathAllowlisted(reqPath string) bool {
	for _, pattern := range g.allowlist {
		pattern = strings.TrimSpace(pattern)
		if pattern == "" {
			continue
		}
		if pattern == reqPath {
			return true
		}
		if strings.HasSuffix(pattern, "/*") {
			prefix := strings.TrimSuffix(pattern, "*")
			if strings.HasPrefix(reqPath, prefix) {
				return true
			}
			continue
		}
		if ok, err := path.Match(pattern, reqPath); err == nil && ok {
			return true
		}
	}
	return false
}

// graphQLQuery extracts the query text from JSON GraphQL bodies or returns
// the raw body for application/graphql requests.
func graphQLQuery(body []byte) string {
	trimmed := bytes.TrimSpace(body)
	if len(trimmed) == 0 {
		return ""
	}
	if trimmed[0] == '{' {
		var envelope struct {
			Query string `json:"query"`
		}
		if err := json.Unmarshal(trimmed, &envelope); err == nil && envelope.Query != "" {
			return envelope.Query
		}
	}
	return string(trimmed)
}

func isMutationQuery(query string) bool {
	s := strings.TrimSpace(query)
	for {
		switch {
		case strings.HasPrefix(s, "#"):
			if idx := strings.IndexByte(s, '\n'); idx >= 0 {
				s = strings.TrimSpace(s[idx+1:])
				continue
			}
			return false
		case strings.HasPrefix(s, "{"):
			// shorthand query, never a mutation
			return false
		}
		break
	}
	lower := strings.ToLower(s)
	if !strings.HasPrefix(lower, "mutation") {
		return false
	}
	if len(lower) == len("mutation") {
		return true
	}
	next := lower[len("mutation")]
	return next == ' ' || next == '\t' || next == '\n' || next == '\r' ||
		next == '{' || next == '(' || next == '_' || (next >= 'a' && next <= 'z') ||
		(next >= '0' && next <= '9')
}
