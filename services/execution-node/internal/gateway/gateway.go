package gateway

import (
	"bufio"
	"bytes"
	"context"
	"crypto/tls"
	"encoding/base64"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net"
	"net/http"
	"strconv"
	"strings"
	"sync"
	"time"
)

const (
	defaultForwardLimit = 32 << 20 // 32 MiB max forwarded/captured body
	defaultHTTPPort     = 80
	defaultHTTPSPort    = 443
)

// Gateway is the deterministic Safety Gateway MITM proxy.
type Gateway struct {
	ca       *CertificateAuthority
	policies *PolicyStore
	breakers *CircuitBreakers
	waf      *WAFSentinel

	sinkMu sync.RWMutex
	sink   Sink

	telemetry         *telemetryBatcher
	telemetryBatch    int
	telemetryInterval time.Duration

	logger       *slog.Logger
	forwardLimit int64
	now          func() time.Time
}

// Option customises a Gateway.
type Option func(*Gateway)

// WithSink installs the event/telemetry/evidence sink.
func WithSink(s Sink) Option { return func(g *Gateway) { g.sink = s } }

// WithLogger overrides the structured logger.
func WithLogger(l *slog.Logger) Option { return func(g *Gateway) { g.logger = l } }

// WithForwardLimit caps how much of a request/response body is buffered.
func WithForwardLimit(limit int64) Option {
	return func(g *Gateway) {
		if limit > 0 {
			g.forwardLimit = limit
		}
	}
}

// WithTelemetryBatch configures telemetry batching (max batch size, interval).
func WithTelemetryBatch(maxBatch int, interval time.Duration) Option {
	return func(g *Gateway) {
		if maxBatch > 0 {
			g.telemetryBatch = maxBatch
		}
		if interval > 0 {
			g.telemetryInterval = interval
		}
	}
}

// New builds a gateway around a CA. Call Close() to flush telemetry.
func New(ca *CertificateAuthority, opts ...Option) *Gateway {
	g := &Gateway{
		ca:                ca,
		policies:          NewPolicyStore(),
		breakers:          NewCircuitBreakers(),
		waf:               NewWAFSentinel(),
		logger:            slog.Default(),
		forwardLimit:      defaultForwardLimit,
		telemetryBatch:    50,
		telemetryInterval: 200 * time.Millisecond,
		now:               time.Now,
	}
	for _, opt := range opts {
		opt(g)
	}
	g.telemetry = newTelemetryBatcher(g.telemetryBatch, g.telemetryInterval, g.currentSink)
	return g
}

// Close flushes pending telemetry and closes idle upstream connections.
func (g *Gateway) Close() {
	if g.telemetry != nil {
		g.telemetry.Close()
	}
	g.policies.mu.RLock()
	for _, p := range g.policies.policies {
		p.transport.CloseIdleConnections()
	}
	g.policies.mu.RUnlock()
}

// SetSink replaces the event sink at runtime.
func (g *Gateway) SetSink(s Sink) {
	g.sinkMu.Lock()
	g.sink = s
	g.sinkMu.Unlock()
}

func (g *Gateway) currentSink() Sink {
	g.sinkMu.RLock()
	defer g.sinkMu.RUnlock()
	return g.sink
}

// SyncPolicy validates, compiles and installs a policy snapshot.
func (g *Gateway) SyncPolicy(policy Policy) error {
	return g.policies.Sync(policy)
}

// GetPolicy returns the active snapshot for an engagement (or default).
func (g *Gateway) GetPolicy(engagementID string) (Policy, bool) {
	return g.policies.GetPolicy(engagementID)
}

func (g *Gateway) emitAlert(alert GatewayAlert) {
	if sink := g.currentSink(); sink != nil {
		sink.OnAlert(alert)
	}
}

type reqMeta struct {
	method       string
	fullURL      string
	requestURI   string
	host         string
	hostHeader   string
	port         int
	path         string
	contentType  string
	headers      http.Header
	body         []byte
	checkpointID string
}

// ServeHTTP implements the forward-proxy entrypoint (plain HTTP + CONNECT).
func (g *Gateway) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	if strings.EqualFold(r.Method, http.MethodConnect) {
		g.handleConnect(w, r)
		return
	}
	if r.URL != nil && r.URL.IsAbs() {
		g.handlePlainHTTP(w, r)
		return
	}
	http.NotFound(w, r)
}

func (g *Gateway) handlePlainHTTP(w http.ResponseWriter, r *http.Request) {
	start := g.now()
	body, err := readAllLimited(r.Body, g.forwardLimit)
	if err != nil {
		http.Error(w, "bad request body", http.StatusBadRequest)
		return
	}
	engID, checkpointID := proxyContext(r)
	cp, ok := g.policies.Resolve(engID)
	hostHeader := r.Host
	if hostHeader == "" {
		hostHeader = r.URL.Host
	}
	meta := &reqMeta{
		method:       r.Method,
		fullURL:      r.URL.String(),
		requestURI:   r.URL.RequestURI(),
		host:         r.URL.Hostname(),
		hostHeader:   hostHeader,
		port:         portOrDefault(r.URL.Port(), defaultHTTPPort),
		path:         r.URL.Path,
		contentType:  r.Header.Get("Content-Type"),
		headers:      r.Header.Clone(),
		body:         body,
		checkpointID: checkpointID,
	}
	var resp *http.Response
	if !ok {
		resp = g.blocked(meta, "", ReasonNoPolicy, http.StatusForbidden, start)
	} else {
		resp = g.process(r.Context(), cp, meta, start)
	}
	writeResponseToWriter(w, resp)
}

func (g *Gateway) handleConnect(w http.ResponseWriter, r *http.Request) {
	start := g.now()
	targetHost, targetPort := splitHostPortDefault(r.Host, defaultHTTPSPort)
	engID, checkpointID := proxyContext(r)
	cp, ok := g.policies.Resolve(engID)
	connectMeta := &reqMeta{
		method:       http.MethodConnect,
		fullURL:      "https://" + r.Host + "/",
		host:         targetHost,
		hostHeader:   r.Host,
		port:         targetPort,
		checkpointID: checkpointID,
	}
	if !ok {
		writeResponseToWriter(w, g.blocked(connectMeta, "", ReasonNoPolicy, http.StatusForbidden, start))
		return
	}
	if !cp.scope.Authorize(targetHost, targetPort, "https://"+r.Host+"/") {
		writeResponseToWriter(w, g.blocked(connectMeta, cp.policy.EngagementID, ReasonOutOfScope, http.StatusForbidden, start))
		return
	}

	hijacker, ok := w.(http.Hijacker)
	if !ok {
		http.Error(w, "hijacking not supported", http.StatusInternalServerError)
		return
	}
	clientConn, rw, err := hijacker.Hijack()
	if err != nil {
		return
	}
	defer func() { _ = clientConn.Close() }()
	if _, err := rw.WriteString("HTTP/1.1 200 Connection Established\r\n\r\n"); err != nil {
		return
	}
	if err := rw.Flush(); err != nil {
		return
	}

	leaf, err := g.ca.LeafCertificate(targetHost)
	if err != nil {
		g.logger.Warn("issue leaf certificate failed", "host", targetHost, "error", err)
		return
	}
	tlsConn := tls.Server(clientConn, &tls.Config{
		Certificates: []tls.Certificate{*leaf},
		MinVersion:   tls.VersionTLS12,
		NextProtos:   []string{"http/1.1"},
	})
	handshakeCtx, cancel := context.WithTimeout(r.Context(), 10*time.Second)
	defer cancel()
	if err := tlsConn.HandshakeContext(handshakeCtx); err != nil {
		g.logger.Debug("client TLS handshake failed", "host", targetHost, "error", err)
		return
	}
	defer func() { _ = tlsConn.Close() }()

	reader := bufio.NewReader(tlsConn)
	for {
		req, err := http.ReadRequest(reader)
		if err != nil {
			return
		}
		reqStart := g.now()
		host, port := targetHost, targetPort
		hostHeader := targetHost
		if req.Host != "" {
			hostHeader = req.Host
			host, port = splitHostPortDefault(req.Host, defaultHTTPSPort)
		}
		req.URL.Scheme = "https"
		req.URL.Host = hostHeader
		fullURL := "https://" + hostHeader + req.URL.RequestURI()
		body, bodyErr := readAllLimited(req.Body, g.forwardLimit)
		if bodyErr != nil {
			return
		}
		meta := &reqMeta{
			method:       req.Method,
			fullURL:      fullURL,
			requestURI:   req.URL.RequestURI(),
			host:         host,
			hostHeader:   hostHeader,
			port:         port,
			path:         req.URL.Path,
			contentType:  req.Header.Get("Content-Type"),
			headers:      req.Header.Clone(),
			body:         body,
			checkpointID: checkpointID,
		}
		resp := g.process(r.Context(), cp, meta, reqStart)
		resp.Close = req.Close
		if err := resp.Write(tlsConn); err != nil {
			return
		}
		if req.Close || resp.Close {
			return
		}
	}
}

func (g *Gateway) process(ctx context.Context, cp *compiledPolicy, meta *reqMeta, start time.Time) *http.Response {
	policy := cp.policy
	eng := policy.EngagementID

	if !cp.scope.Authorize(meta.host, meta.port, meta.fullURL) {
		return g.blocked(meta, eng, ReasonOutOfScope, http.StatusForbidden, start)
	}
	if reason, allowed := cp.guard.Check(meta.method, meta.path, meta.fullURL, meta.body, meta.contentType); !allowed {
		return g.blocked(meta, eng, reason, http.StatusForbidden, start)
	}
	if allowed, reason := g.breakers.Allow(eng, meta.host, policy.SafetyPolicy); !allowed {
		status := http.StatusTooManyRequests
		if reason == ReasonCircuitOpen {
			status = http.StatusServiceUnavailable
		}
		return g.blocked(meta, eng, reason, status, start)
	}

	upReq, err := http.NewRequestWithContext(ctx, meta.method, meta.fullURL, bytes.NewReader(meta.body))
	if err != nil {
		return g.blocked(meta, eng, ReasonPolicyDenied, http.StatusBadRequest, start)
	}
	copyRequestHeaders(upReq.Header, meta.headers)
	upReq.Host = meta.hostHeader
	upReq.ContentLength = int64(len(meta.body))

	resp, err := cp.transport.RoundTrip(upReq)
	if err != nil {
		if errors.Is(err, ErrOutOfScope) {
			return g.blocked(meta, eng, ReasonOutOfScope, http.StatusForbidden, start)
		}
		g.recordBreakerOutcome(eng, meta, true, 0, err.Error())
		body := []byte("Bad Gateway: upstream request failed\n")
		g.telemetry.enqueue(TrafficRecord{
			EngagementID: eng, CheckpointNodeID: meta.checkpointID, Method: meta.method,
			URL: meta.fullURL, StatusCode: http.StatusBadGateway,
			LatencyMs:     g.now().Sub(start).Milliseconds(),
			ResponseBytes: int64(len(body)),
		})
		return rawResponse(http.StatusBadGateway, http.Header{"Content-Type": []string{"text/plain; charset=utf-8"}}, body)
	}
	defer func() { _ = resp.Body.Close() }()

	respBody, readErr := readAllLimited(resp.Body, g.forwardLimit)
	if readErr != nil {
		g.recordBreakerOutcome(eng, meta, true, http.StatusBadGateway, readErr.Error())
		body := []byte("Bad Gateway: failed to read upstream response\n")
		return rawResponse(http.StatusBadGateway, http.Header{"Content-Type": []string{"text/plain; charset=utf-8"}}, body)
	}

	failed := resp.StatusCode == 502 || resp.StatusCode == 503 || resp.StatusCode == 504
	g.recordBreakerOutcome(eng, meta, failed, resp.StatusCode, "")

	if vendor, alert := g.waf.Inspect(eng, meta.host, resp.StatusCode, resp.Header, respBody); alert != nil {
		alert.CheckpointNodeID = meta.checkpointID
		g.emitAlert(*alert)
	} else if vendor != "" {
		g.logger.Debug("waf fingerprint observed", "host", meta.host, "vendor", vendor)
	}

	reqDump := DumpRequest(meta.method, meta.requestURI, meta.hostHeader, meta.headers, meta.body)
	respDump := DumpResponse(resp.StatusCode, resp.Header, respBody)
	capsule := BuildEvidenceCapsule(eng, reqDump, respDump, policy.SafetyPolicy.MaxEvidenceBodyBytes)
	if sink := g.currentSink(); sink != nil {
		if evidenceErr := sink.OnEvidence(capsule); evidenceErr != nil {
			g.logger.Warn("evidence upload failed", "evidence_id", capsule.EvidenceID, "error", evidenceErr)
		}
	}

	latency := g.now().Sub(start).Milliseconds()
	g.telemetry.enqueue(TrafficRecord{
		EngagementID:     eng,
		CheckpointNodeID: meta.checkpointID,
		Method:           meta.method,
		URL:              meta.fullURL,
		StatusCode:       resp.StatusCode,
		LatencyMs:        latency,
		ResponseBytes:    int64(len(respBody)),
		EvidenceSHA256:   capsule.SHA256,
	})

	resp.Body = io.NopCloser(bytes.NewReader(respBody))
	resp.ContentLength = int64(len(respBody))
	resp.TransferEncoding = nil
	resp.Header.Del("Transfer-Encoding")
	resp.Header.Set("Content-Length", strconv.Itoa(len(respBody)))
	return resp
}

func (g *Gateway) recordBreakerOutcome(eng string, meta *reqMeta, failed bool, status int, detail string) {
	if !g.breakers.Record(eng, meta.host, failed) {
		return
	}
	if detail == "" {
		detail = fmt.Sprintf("target %s failure ratio exceeded threshold (last status %d)", meta.host, status)
	}
	g.emitAlert(GatewayAlert{
		Type:             AlertTargetDegraded,
		EngagementID:     eng,
		Host:             meta.host,
		CheckpointNodeID: meta.checkpointID,
		Detail:           detail,
		MetricValue:      0.3,
		Timestamp:        g.now(),
	})
}

func (g *Gateway) blocked(meta *reqMeta, engagementID, reason string, status int, start time.Time) *http.Response {
	resp := syntheticBlockedResponse(reason, status)
	g.telemetry.enqueue(TrafficRecord{
		EngagementID:     engagementID,
		CheckpointNodeID: meta.checkpointID,
		Method:           meta.method,
		URL:              meta.fullURL,
		StatusCode:       status,
		LatencyMs:        g.now().Sub(start).Milliseconds(),
		ResponseBytes:    resp.ContentLength,
		BlockReason:      reason,
	})
	return resp
}

func syntheticBlockedResponse(reason string, status int) *http.Response {
	body := []byte(fmt.Sprintf(`{"blocked":true,"reason":%q,"message":"Blocked by NemesisX Safety Gateway"}`+"\n", reason))
	header := http.Header{
		"Content-Type":           []string{"application/json; charset=utf-8"},
		"X-Nemesis-Block-Reason": []string{reason},
		"Content-Length":         []string{strconv.Itoa(len(body))},
	}
	resp := rawResponse(status, header, body)
	return resp
}

func rawResponse(status int, header http.Header, body []byte) *http.Response {
	if header == nil {
		header = http.Header{}
	}
	if header.Get("Content-Length") == "" {
		header.Set("Content-Length", strconv.Itoa(len(body)))
	}
	return &http.Response{
		StatusCode:    status,
		Status:        fmt.Sprintf("%d %s", status, http.StatusText(status)),
		Proto:         "HTTP/1.1",
		ProtoMajor:    1,
		ProtoMinor:    1,
		Header:        header,
		Body:          io.NopCloser(bytes.NewReader(body)),
		ContentLength: int64(len(body)),
	}
}

func writeResponseToWriter(w http.ResponseWriter, resp *http.Response) {
	defer func() { _ = resp.Body.Close() }()
	for key, values := range resp.Header {
		if strings.EqualFold(key, "Content-Length") {
			continue
		}
		for _, value := range values {
			w.Header().Add(key, value)
		}
	}
	if resp.ContentLength >= 0 {
		w.Header().Set("Content-Length", strconv.FormatInt(resp.ContentLength, 10))
	}
	w.WriteHeader(resp.StatusCode)
	_, _ = io.Copy(w, resp.Body)
}

func readAllLimited(r io.Reader, limit int64) ([]byte, error) {
	if r == nil {
		return nil, nil
	}
	if limit <= 0 {
		limit = defaultForwardLimit
	}
	return io.ReadAll(io.LimitReader(r, limit))
}

func copyRequestHeaders(dst, src http.Header) {
	for key, values := range src {
		if strings.EqualFold(key, "Proxy-Authorization") || strings.EqualFold(key, "Proxy-Connection") ||
			strings.EqualFold(key, "Host") || strings.EqualFold(key, "Content-Length") {
			continue
		}
		for _, value := range values {
			dst.Add(key, value)
		}
	}
}

// proxyContext extracts engagement / checkpoint hints from headers or the
// Proxy-Authorization Basic credentials (username:password).
func proxyContext(r *http.Request) (string, string) {
	engID := strings.TrimSpace(r.Header.Get("X-Nemesis-Engagement-Id"))
	checkpointID := strings.TrimSpace(r.Header.Get("X-Nemesis-Checkpoint-Id"))
	if auth := r.Header.Get("Proxy-Authorization"); auth != "" {
		const basicPrefix = "Basic "
		if len(auth) > len(basicPrefix) && strings.EqualFold(auth[:len(basicPrefix)], basicPrefix) {
			if decoded, err := base64.StdEncoding.DecodeString(strings.TrimSpace(auth[len(basicPrefix):])); err == nil {
				parts := strings.SplitN(string(decoded), ":", 2)
				if engID == "" {
					engID = strings.TrimSpace(parts[0])
				}
				if checkpointID == "" && len(parts) == 2 {
					checkpointID = strings.TrimSpace(parts[1])
				}
			}
		}
	}
	return engID, checkpointID
}

func splitHostPortDefault(hostport string, defaultPort int) (string, int) {
	host, portStr, err := net.SplitHostPort(hostport)
	if err == nil {
		if port, convErr := strconv.Atoi(portStr); convErr == nil && port > 0 {
			return strings.Trim(host, "[]"), port
		}
		return strings.Trim(host, "[]"), defaultPort
	}
	return strings.Trim(strings.TrimSpace(hostport), "[]"), defaultPort
}

func portOrDefault(portStr string, defaultPort int) int {
	if portStr == "" {
		return defaultPort
	}
	if port, err := strconv.Atoi(portStr); err == nil && port > 0 {
		return port
	}
	return defaultPort
}
