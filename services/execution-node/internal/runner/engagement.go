package runner

import (
	"net/url"
	"strings"
)

func proxyURLWithEngagement(rawURL, engagementID string) string {
	trimmed := strings.TrimSpace(engagementID)
	if rawURL == "" || trimmed == "" {
		return rawURL
	}
	parsed, err := url.Parse(rawURL)
	if err != nil || parsed.Host == "" {
		return rawURL
	}
	parsed.User = url.User(trimmed)
	return parsed.String()
}
