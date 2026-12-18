package runner

import (
	"context"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/json"
	"encoding/pem"
	"errors"
	"fmt"
	"net"
	"os"
	"path/filepath"
	"time"

	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials"

	runnerv1 "github.com/X9st/NemesisX/services/execution-node/gen/runner/v1"
)

// EnrollConfig holds everything needed to obtain or reuse runner credentials.
type EnrollConfig struct {
	ControlPlaneAddr string
	CACertPath       string
	StateDir         string
	BootstrapToken   string
	RunnerName       string
	Labels           map[string]string
	AgentVersion     string
}

// Credentials is the persisted mTLS identity of a runner node.
type Credentials struct {
	RunnerID    string
	CertPEM     []byte
	KeyPEM      []byte
	CAPEM       []byte
	ExpiresAtMs int64
	// Endpoint is the mTLS gRPC endpoint for sessions (returned by enrollment).
	Endpoint string
}

type runnerState struct {
	RunnerID             string `json:"runner_id"`
	CertExpiresAtMs      int64  `json:"cert_expires_at_ms"`
	ControlPlaneEndpoint string `json:"control_plane_endpoint"`
	RunnerName           string `json:"runner_name"`
}

// EnsureCredentials loads the node certificate from StateDir, or performs the
// one-time bootstrap enrollment (CSR exchange) when no valid identity exists.
func EnsureCredentials(ctx context.Context, cfg EnrollConfig) (*Credentials, error) {
	if cfg.StateDir == "" {
		return nil, errors.New("runner state dir is required")
	}
	if cfg.ControlPlaneAddr == "" {
		return nil, errors.New("control plane address is required")
	}
	if err := os.MkdirAll(cfg.StateDir, 0o700); err != nil {
		return nil, fmt.Errorf("create runner state dir: %w", err)
	}

	keyPath := filepath.Join(cfg.StateDir, "runner.key")
	certPath := filepath.Join(cfg.StateDir, "runner.crt")
	metaPath := filepath.Join(cfg.StateDir, "runner.json")
	savedCAPath := filepath.Join(cfg.StateDir, "control-plane-ca.pem")

	if creds, ok := loadSavedCredentials(cfg, keyPath, certPath, metaPath, savedCAPath); ok {
		return creds, nil
	}

	if cfg.BootstrapToken == "" {
		return nil, errors.New("no runner certificate in state dir and no bootstrap token provided")
	}
	caPEM, err := os.ReadFile(cfg.CACertPath)
	if err != nil {
		return nil, fmt.Errorf("read control plane CA certificate: %w", err)
	}
	roots := x509.NewCertPool()
	if !roots.AppendCertsFromPEM(caPEM) {
		return nil, errors.New("invalid control plane CA certificate")
	}

	key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		return nil, fmt.Errorf("generate runner key: %w", err)
	}
	csrDER, err := x509.CreateCertificateRequest(rand.Reader, &x509.CertificateRequest{
		Subject: pkix.Name{CommonName: cfg.RunnerName, Organization: []string{"NemesisX Runner"}},
	}, key)
	if err != nil {
		return nil, fmt.Errorf("create CSR: %w", err)
	}
	csrPEM := pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE REQUEST", Bytes: csrDER})

	serverName, err := hostFromAddr(cfg.ControlPlaneAddr)
	if err != nil {
		return nil, err
	}
	tlsCfg := &tls.Config{
		RootCAs:    roots,
		ServerName: serverName,
		MinVersion: tls.VersionTLS12,
	}
	conn, err := grpc.NewClient(cfg.ControlPlaneAddr, grpc.WithTransportCredentials(credentials.NewTLS(tlsCfg)))
	if err != nil {
		return nil, fmt.Errorf("dial control plane for enrollment: %w", err)
	}
	defer func() { _ = conn.Close() }()

	client := runnerv1.NewRunnerControlServiceClient(conn)
	enrollCtx, cancel := context.WithTimeout(ctx, 20*time.Second)
	defer cancel()
	resp, err := client.EnrollRunner(enrollCtx, &runnerv1.EnrollRunnerRequest{
		BootstrapToken: cfg.BootstrapToken,
		RunnerName:     cfg.RunnerName,
		Labels:         cfg.Labels,
		CsrPem:         string(csrPEM),
		AgentVersion:   cfg.AgentVersion,
	})
	if err != nil {
		return nil, fmt.Errorf("EnrollRunner RPC failed: %w", err)
	}
	if resp.GetRunnerId() == "" || resp.GetClientCertPem() == "" || resp.GetCaCertPem() == "" {
		return nil, errors.New("EnrollRunner returned an incomplete response")
	}

	keyDER, err := x509.MarshalECPrivateKey(key)
	if err != nil {
		return nil, fmt.Errorf("marshal runner key: %w", err)
	}
	keyPEM := pem.EncodeToMemory(&pem.Block{Type: "EC PRIVATE KEY", Bytes: keyDER})
	if err := os.WriteFile(keyPath, keyPEM, 0o600); err != nil {
		return nil, fmt.Errorf("write runner key: %w", err)
	}
	if err := os.WriteFile(certPath, []byte(resp.GetClientCertPem()), 0o600); err != nil {
		return nil, fmt.Errorf("write runner certificate: %w", err)
	}
	if err := os.WriteFile(savedCAPath, []byte(resp.GetCaCertPem()), 0o644); err != nil {
		return nil, fmt.Errorf("write control plane CA: %w", err)
	}
	state := runnerState{
		RunnerID:             resp.GetRunnerId(),
		CertExpiresAtMs:      resp.GetCertExpiresAtMs(),
		ControlPlaneEndpoint: resp.GetControlPlaneEndpoint(),
		RunnerName:           cfg.RunnerName,
	}
	encoded, err := json.MarshalIndent(state, "", "  ")
	if err != nil {
		return nil, fmt.Errorf("marshal runner state: %w", err)
	}
	if err := os.WriteFile(metaPath, encoded, 0o600); err != nil {
		return nil, fmt.Errorf("write runner state: %w", err)
	}

	endpoint := resp.GetControlPlaneEndpoint()
	if endpoint == "" {
		endpoint = cfg.ControlPlaneAddr
	}
	return &Credentials{
		RunnerID:    resp.GetRunnerId(),
		CertPEM:     []byte(resp.GetClientCertPem()),
		KeyPEM:      keyPEM,
		CAPEM:       []byte(resp.GetCaCertPem()),
		ExpiresAtMs: resp.GetCertExpiresAtMs(),
		Endpoint:    endpoint,
	}, nil
}

func loadSavedCredentials(cfg EnrollConfig, keyPath, certPath, metaPath, savedCAPath string) (*Credentials, bool) {
	keyPEM, err := os.ReadFile(keyPath)
	if err != nil {
		return nil, false
	}
	certPEM, err := os.ReadFile(certPath)
	if err != nil {
		return nil, false
	}
	rawMeta, err := os.ReadFile(metaPath)
	if err != nil {
		return nil, false
	}
	var state runnerState
	if err := json.Unmarshal(rawMeta, &state); err != nil || state.RunnerID == "" {
		return nil, false
	}
	nowMs := time.Now().UnixMilli()
	if state.CertExpiresAtMs > 0 && state.CertExpiresAtMs < nowMs {
		return nil, false
	}
	if _, err := tls.X509KeyPair(certPEM, keyPEM); err != nil {
		return nil, false
	}
	caPEM, err := os.ReadFile(cfg.CACertPath)
	if err != nil || len(caPEM) == 0 {
		caPEM, err = os.ReadFile(savedCAPath)
		if err != nil {
			return nil, false
		}
	}
	endpoint := state.ControlPlaneEndpoint
	if endpoint == "" {
		endpoint = cfg.ControlPlaneAddr
	}
	return &Credentials{
		RunnerID:    state.RunnerID,
		CertPEM:     certPEM,
		KeyPEM:      keyPEM,
		CAPEM:       caPEM,
		ExpiresAtMs: state.CertExpiresAtMs,
		Endpoint:    endpoint,
	}, true
}

func hostFromAddr(addr string) (string, error) {
	host, _, err := net.SplitHostPort(addr)
	if err != nil {
		return "", fmt.Errorf("invalid control plane address %q: %w", addr, err)
	}
	if host == "" {
		return "", fmt.Errorf("control plane address %q has no host", addr)
	}
	return host, nil
}

// ClientTLSConfig builds the mTLS configuration presented to the control plane.
func ClientTLSConfig(creds *Credentials) (*tls.Config, error) {
	cert, err := tls.X509KeyPair(creds.CertPEM, creds.KeyPEM)
	if err != nil {
		return nil, fmt.Errorf("load runner client certificate: %w", err)
	}
	roots := x509.NewCertPool()
	if !roots.AppendCertsFromPEM(creds.CAPEM) {
		return nil, errors.New("invalid control plane CA in credentials")
	}
	return &tls.Config{
		RootCAs:      roots,
		Certificates: []tls.Certificate{cert},
		MinVersion:   tls.VersionTLS13,
	}, nil
}
