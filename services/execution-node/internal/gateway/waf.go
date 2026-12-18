package gateway

import (
	"net/http"
	"strings"
	"sync"
	"time"
)

type wafKey struct {
	engagementID string
	host         string
}

// WAFSentinel inspects upstream responses for common WAF block/challenge
// fingerprints and raises WAF_DETECTED alerts when they repeat.
type WAFSentinel struct {
	mu         sync.Mutex
	now        func() time.Time
	window     time.Duration
	cooldown   time.Duration
	threshold  int
	detections map[wafKey][]time.Time
	lastAlert  map[wafKey]time.Time
}

// NewWAFSentinel builds a sentinel with defaults (2 hits within 10s, 30s alert
// cooldown per host).
func NewWAFSentinel() *WAFSentinel {
	return &WAFSentinel{
		now:        time.Now,
		window:     10 * time.Second,
		cooldown:   30 * time.Second,
		threshold:  2,
		detections: make(map[wafKey][]time.Time),
		lastAlert:  make(map[wafKey]time.Time),
	}
}

// DetectWAF returns the matched WAF vendor fingerprint, or "" if none match.
func DetectWAF(status int, headers http.Header, body []byte) string {
	if status < 400 {
		return ""
	}
	server := strings.ToLower(headers.Get("Server"))
	lowerBody := strings.ToLower(string(body))

	switch {
	case headers.Get("Cf-Ray") != "" || strings.Contains(server, "cloudflare") ||
		strings.Contains(lowerBody, "attention required! | cloudflare") ||
		strings.Contains(lowerBody, "cf-chl") || strings.Contains(lowerBody, "just a moment..."):
		return "cloudflare"
	case strings.Contains(lowerBody, "aws waf") ||
		(strings.Contains(lowerBody, "request blocked") &&
			(headers.Get("X-Amzn-Requestid") != "" || strings.Contains(lowerBody, "aws"))):
		return "aws-waf"
	case strings.Contains(lowerBody, "errors.aliyun.com") ||
		(strings.Contains(lowerBody, "aliyun") && strings.Contains(lowerBody, "waf")):
		return "aliyun-waf"
	case strings.Contains(lowerBody, "modsecurity") || strings.Contains(lowerBody, "mod security") ||
		strings.Contains(server, "mod_security"):
		return "modsecurity"
	case strings.Contains(lowerBody, "_incapsula_resource") || strings.Contains(lowerBody, "incapsula incident id"):
		return "imperva"
	case strings.Contains(server, "akamaighost") ||
		(strings.Contains(lowerBody, "reference #") && strings.Contains(lowerBody, "akamai")):
		return "akamai"
	case strings.Contains(lowerBody, "the requested url was rejected") && strings.Contains(lowerBody, "support id"):
		return "f5-asm"
	case strings.Contains(lowerBody, "captcha") || strings.Contains(lowerBody, "challenge-platform") ||
		strings.Contains(lowerBody, "__cf_chl"):
		return "generic-challenge"
	default:
		return ""
	}
}

// Inspect analyses one response and returns the matched vendor plus an alert
// when the detection threshold is reached and the host is off cooldown.
func (w *WAFSentinel) Inspect(engagementID, host string, status int, headers http.Header, body []byte) (string, *GatewayAlert) {
	vendor := DetectWAF(status, headers, body)
	if vendor == "" {
		return "", nil
	}
	now := w.now()
	key := wafKey{engagementID: engagementID, host: host}

	w.mu.Lock()
	defer w.mu.Unlock()

	recent := w.detections[key][:0]
	for _, ts := range w.detections[key] {
		if now.Sub(ts) <= w.window {
			recent = append(recent, ts)
		}
	}
	recent = append(recent, now)
	w.detections[key] = recent

	if len(recent) < w.threshold {
		return vendor, nil
	}
	if last, ok := w.lastAlert[key]; ok && now.Sub(last) < w.cooldown {
		return vendor, nil
	}
	w.lastAlert[key] = now
	w.detections[key] = nil
	return vendor, &GatewayAlert{
		Type:         AlertWAFDetected,
		EngagementID: engagementID,
		Host:         host,
		Detail:       "WAF challenge detected: " + vendor,
		MetricValue:  float64(len(recent)),
		Timestamp:    now,
	}
}
