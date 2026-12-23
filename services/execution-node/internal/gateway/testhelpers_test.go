package gateway

import (
	"bytes"
	"compress/gzip"
	"context"
	"crypto/sha256"
	"crypto/tls"
	"crypto/x509"
	"encoding/hex"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"net/url"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

// newLocalServer starts an httptest.Server on an IPv4-only loopback listener.
// httptest.NewUnstartedServer internally probes dual-stack ":0" which fails on
// hosts where IPv6 loopback socket buffers are restricted (WSAENOBUFS).
func newLocalServer(h http.Handler) *httptest.Server {
	ln, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		panic("listen tcp4: " + err.Error())
	}
	ts := &httptest.Server{Listener: ln, Config: &http.Server{Handler: h}}
	ts.Start()
	return ts
}

// newLocalTLSServer is httptest.Server.StartTLS on an IPv4-only listener.
func newLocalTLSServer(h http.Handler) *httptest.Server {
	ln, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		panic("listen tcp4: " + err.Error())
	}
	ts := &httptest.Server{Listener: ln, Config: &http.Server{Handler: h}}
	ts.StartTLS()
	return ts
}

func gunzip(t *testing.T, data []byte) string {
	t.Helper()
	zr, err := gzip.NewReader(bytes.NewReader(data))
	if err != nil {
		t.Fatalf("gzip reader: %v", err)
	}
	defer func() { _ = zr.Close() }()
	out, err := io.ReadAll(zr)
	if err != nil {
		t.Fatalf("gunzip read: %v", err)
	}
	return string(out)
}

func sha256Hex(data []byte) string {
	sum := sha256.Sum256(data)
	return hex.EncodeToString(sum[:])
}

type recordingSink struct {
	mu       sync.Mutex
	traffic  []TrafficRecord
	alerts   []GatewayAlert
	evidence []EvidenceCapsule
	evErr    error
}

func (s *recordingSink) OnTraffic(records []TrafficRecord) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.traffic = append(s.traffic, records...)
}

func (s *recordingSink) OnAlert(alert GatewayAlert) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.alerts = append(s.alerts, alert)
}

func (s *recordingSink) OnEvidence(capsule EvidenceCapsule) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.evErr != nil {
		return s.evErr
	}
	s.evidence = append(s.evidence, capsule)
	return nil
}

func (s *recordingSink) Traffic() []TrafficRecord {
	s.mu.Lock()
	defer s.mu.Unlock()
	return append([]TrafficRecord(nil), s.traffic...)
}

func (s *recordingSink) Alerts() []GatewayAlert {
	s.mu.Lock()
	defer s.mu.Unlock()
	return append([]GatewayAlert(nil), s.alerts...)
}

func (s *recordingSink) Evidence() []EvidenceCapsule {
	s.mu.Lock()
	defer s.mu.Unlock()
	return append([]EvidenceCapsule(nil), s.evidence...)
}

func allowLocalPolicy(engagementID string) Policy {
	return Policy{
		EngagementID:  engagementID,
		OperationMode: ModeActiveVerify,
		ScopeRules: []ScopeRule{
			{RuleID: "allow-loopback", Effect: EffectAllow, MatchType: MatchCIDR, Pattern: "127.0.0.1/32"},
			{RuleID: "allow-v6-loopback", Effect: EffectAllow, MatchType: MatchCIDR, Pattern: "::1/128"},
		},
		SafetyPolicy: SafetyPolicy{
			MaxQPS:                    1000,
			BreakerErrorRateThreshold: 0.5,
			BreakerWindowSeconds:      10,
		},
	}
}

type gatewayEnv struct {
	gw           *Gateway
	ca           *CertificateAuthority
	proxyServer  *httptest.Server
	proxyURL     *url.URL
	sink         *recordingSink
	client       *http.Client
	mu           sync.Mutex
	engagementID string
}

func (e *gatewayEnv) syncPolicy(policy Policy) error {
	if err := e.gw.SyncPolicy(policy); err != nil {
		return err
	}
	e.mu.Lock()
	e.engagementID = policy.EngagementID
	e.mu.Unlock()
	return nil
}

func (e *gatewayEnv) currentEngagement() string {
	e.mu.Lock()
	defer e.mu.Unlock()
	return e.engagementID
}

type engagementHeaderTransport struct {
	base http.RoundTripper
	env  *gatewayEnv
}

func (t *engagementHeaderTransport) RoundTrip(req *http.Request) (*http.Response, error) {
	clone := req.Clone(req.Context())
	if clone.Header.Get("X-Nemesis-Engagement-Id") == "" {
		if id := t.env.currentEngagement(); id != "" {
			clone.Header.Set("X-Nemesis-Engagement-Id", id)
		}
	}
	return t.base.RoundTrip(clone)
}

func newGatewayEnv(t *testing.T, opts ...Option) *gatewayEnv {
	t.Helper()
	ca, err := NewCertificateAuthority("Test CA")
	if err != nil {
		t.Fatalf("new CA: %v", err)
	}
	sink := &recordingSink{}
	all := append([]Option{WithSink(sink), WithTelemetryBatch(1, 5*time.Millisecond)}, opts...)
	gw := New(ca, all...)
	proxyServer := newLocalServer(gw)
	t.Cleanup(func() {
		proxyServer.Close()
		gw.Close()
	})
	proxyURL, err := url.Parse(proxyServer.URL)
	if err != nil {
		t.Fatalf("parse proxy url: %v", err)
	}
	pool := x509.NewCertPool()
	if !pool.AppendCertsFromPEM(ca.CertPEM) {
		t.Fatal("failed to add gateway CA to pool")
	}
	env := &gatewayEnv{
		gw: gw, ca: ca, proxyServer: proxyServer, proxyURL: proxyURL, sink: sink,
	}
	base := &http.Transport{
		Proxy:             http.ProxyURL(proxyURL),
		TLSClientConfig:   &tls.Config{RootCAs: pool, MinVersion: tls.VersionTLS12},
		DisableKeepAlives: true,
		GetProxyConnectHeader: func(_ context.Context, _ *url.URL, _ string) (http.Header, error) {
			if id := env.currentEngagement(); id != "" {
				return http.Header{"X-Nemesis-Engagement-Id": []string{id}}, nil
			}
			return nil, nil
		},
	}
	env.client = &http.Client{
		Timeout:   5 * time.Second,
		Transport: &engagementHeaderTransport{base: base, env: env},
	}
	return env
}

func newCountingBackend(t *testing.T, handler http.HandlerFunc) (*httptest.Server, *atomic.Int64) {
	t.Helper()
	var hits atomic.Int64
	srv := newLocalServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		hits.Add(1)
		handler(w, r)
	}))
	t.Cleanup(srv.Close)
	return srv, &hits
}

func waitForCondition(t *testing.T, timeout time.Duration, check func() bool) bool {
	t.Helper()
	deadline := time.Now().Add(timeout)
	for time.Now().Before(deadline) {
		if check() {
			return true
		}
		time.Sleep(10 * time.Millisecond)
	}
	return false
}
