package gateway

import (
	"context"
	"net/http"
	"strings"
)

type engagementContextKey struct{}

// WithEngagementID attaches the current engagement id to an outbound context
// so the proxy transport can forward it on CONNECT requests.
func WithEngagementID(ctx context.Context, engagementID string) context.Context {
	if strings.TrimSpace(engagementID) == "" {
		return ctx
	}
	return context.WithValue(ctx, engagementContextKey{}, strings.TrimSpace(engagementID))
}

// EngagementIDFromContext returns the engagement id attached to ctx, if any.
func EngagementIDFromContext(ctx context.Context) string {
	value, _ := ctx.Value(engagementContextKey{}).(string)
	return strings.TrimSpace(value)
}

// ProxyConnectHeader builds the CONNECT headers for the engagement in ctx.
func ProxyConnectHeader(ctx context.Context) http.Header {
	engagementID := EngagementIDFromContext(ctx)
	if engagementID == "" {
		return nil
	}
	return http.Header{"X-Nemesis-Engagement-Id": []string{engagementID}}
}
