package gateway

import (
	"container/list"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/pem"
	"fmt"
	"math/big"
	"net"
	"os"
	"path/filepath"
	"sync"
	"time"
)

const (
	defaultLeafTTL = 24 * time.Hour
	leafCacheLimit = 256
)

// CertificateAuthority issues the gateway root CA and per-host leaf certs.
// Leaf certificates are cached in memory (LRU) and never persisted.
type CertificateAuthority struct {
	Cert    *x509.Certificate
	CertPEM []byte
	Key     *ecdsa.PrivateKey

	mu      sync.Mutex
	leafTTL time.Duration
	order   *list.List
	entries map[string]*list.Element
	nowFunc func() time.Time
}

type leafEntry struct {
	host      string
	notAfter  time.Time
	tlsCert   tls.Certificate
	certPEM   []byte
	privateTo *ecdsa.PrivateKey
}

// NewCertificateAuthority generates a brand new root CA keypair.
func NewCertificateAuthority(commonName string) (*CertificateAuthority, error) {
	if commonName == "" {
		commonName = "NemesisX SafetyGateway Root CA"
	}
	key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		return nil, fmt.Errorf("generate CA key: %w", err)
	}
	serial, err := randSerial()
	if err != nil {
		return nil, err
	}
	now := time.Now()
	tmpl := &x509.Certificate{
		SerialNumber:          serial,
		Subject:               pkix.Name{CommonName: commonName, Organization: []string{"NemesisX"}},
		NotBefore:             now.Add(-time.Hour),
		NotAfter:              now.AddDate(10, 0, 0),
		KeyUsage:              x509.KeyUsageCertSign | x509.KeyUsageCRLSign | x509.KeyUsageDigitalSignature,
		BasicConstraintsValid: true,
		IsCA:                  true,
		MaxPathLen:            0,
		MaxPathLenZero:        true,
	}
	der, err := x509.CreateCertificate(rand.Reader, tmpl, tmpl, &key.PublicKey, key)
	if err != nil {
		return nil, fmt.Errorf("create CA certificate: %w", err)
	}
	cert, err := x509.ParseCertificate(der)
	if err != nil {
		return nil, fmt.Errorf("parse CA certificate: %w", err)
	}
	return &CertificateAuthority{
		Cert:    cert,
		CertPEM: pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: der}),
		Key:     key,
		leafTTL: defaultLeafTTL,
		order:   list.New(),
		entries: make(map[string]*list.Element),
		nowFunc: time.Now,
	}, nil
}

// LoadOrCreateCA loads ca.crt / ca.key from dir, generating and persisting a
// new CA when they do not exist yet.
func LoadOrCreateCA(dir string) (*CertificateAuthority, error) {
	certPath := filepath.Join(dir, "gateway-ca.crt")
	keyPath := filepath.Join(dir, "gateway-ca.key")
	if certPEM, err := os.ReadFile(certPath); err == nil {
		if keyPEM, keyErr := os.ReadFile(keyPath); keyErr == nil {
			ca, parseErr := parseCA(certPEM, keyPEM)
			if parseErr == nil {
				return ca, nil
			}
		}
	}

	ca, err := NewCertificateAuthority("")
	if err != nil {
		return nil, err
	}
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return nil, fmt.Errorf("create CA dir: %w", err)
	}
	keyDER, err := x509.MarshalECPrivateKey(ca.Key)
	if err != nil {
		return nil, fmt.Errorf("marshal CA key: %w", err)
	}
	keyPEM := pem.EncodeToMemory(&pem.Block{Type: "EC PRIVATE KEY", Bytes: keyDER})
	if err := os.WriteFile(certPath, ca.CertPEM, 0o644); err != nil {
		return nil, fmt.Errorf("write CA cert: %w", err)
	}
	if err := os.WriteFile(keyPath, keyPEM, 0o600); err != nil {
		return nil, fmt.Errorf("write CA key: %w", err)
	}
	return ca, nil
}

func parseCA(certPEM, keyPEM []byte) (*CertificateAuthority, error) {
	certBlock, _ := pem.Decode(certPEM)
	if certBlock == nil {
		return nil, fmt.Errorf("invalid CA certificate PEM")
	}
	cert, err := x509.ParseCertificate(certBlock.Bytes)
	if err != nil {
		return nil, err
	}
	keyBlock, _ := pem.Decode(keyPEM)
	if keyBlock == nil {
		return nil, fmt.Errorf("invalid CA key PEM")
	}
	key, err := x509.ParseECPrivateKey(keyBlock.Bytes)
	if err != nil {
		return nil, err
	}
	return &CertificateAuthority{
		Cert:    cert,
		CertPEM: certPEM,
		Key:     key,
		leafTTL: defaultLeafTTL,
		order:   list.New(),
		entries: make(map[string]*list.Element),
		nowFunc: time.Now,
	}, nil
}

// WriteCAFile writes the root CA certificate PEM to path (for sandboxes and
// clients that need to trust the MITM proxy).
func (ca *CertificateAuthority) WriteCAFile(path string) error {
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	return os.WriteFile(path, ca.CertPEM, 0o644)
}

// LeafCertificate returns (and caches) a leaf certificate for host.
func (ca *CertificateAuthority) LeafCertificate(host string) (*tls.Certificate, error) {
	now := ca.nowFunc()

	ca.mu.Lock()
	defer ca.mu.Unlock()

	if elem, ok := ca.entries[host]; ok {
		entry := elem.Value.(*leafEntry)
		if now.Before(entry.notAfter) {
			ca.order.MoveToFront(elem)
			return &entry.tlsCert, nil
		}
		ca.order.Remove(elem)
		delete(ca.entries, host)
	}

	leafCert, entry, err := ca.issueLeaf(host, now)
	if err != nil {
		return nil, err
	}
	_ = leafCert
	elem := ca.order.PushFront(entry)
	ca.entries[host] = elem
	for ca.order.Len() > leafCacheLimit {
		back := ca.order.Back()
		if back == nil {
			break
		}
		old := back.Value.(*leafEntry)
		ca.order.Remove(back)
		delete(ca.entries, old.host)
	}
	return &entry.tlsCert, nil
}

// LeafPEM returns the PEM encoded leaf certificate for host (for debugging).
func (ca *CertificateAuthority) LeafPEM(host string) ([]byte, error) {
	ca.mu.Lock()
	defer ca.mu.Unlock()
	if elem, ok := ca.entries[host]; ok {
		entry := elem.Value.(*leafEntry)
		out := make([]byte, len(entry.certPEM))
		copy(out, entry.certPEM)
		return out, nil
	}
	return nil, fmt.Errorf("host %q not cached", host)
}

func (ca *CertificateAuthority) issueLeaf(host string, now time.Time) (tls.Certificate, *leafEntry, error) {
	key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		return tls.Certificate{}, nil, fmt.Errorf("generate leaf key: %w", err)
	}
	serial, err := randSerial()
	if err != nil {
		return tls.Certificate{}, nil, err
	}
	tmpl := &x509.Certificate{
		SerialNumber: serial,
		Subject:      pkix.Name{CommonName: host, Organization: []string{"NemesisX SafetyGateway"}},
		NotBefore:    now.Add(-time.Hour),
		NotAfter:     now.Add(ca.leafTTL),
		KeyUsage:     x509.KeyUsageDigitalSignature | x509.KeyUsageKeyEncipherment,
		ExtKeyUsage:  []x509.ExtKeyUsage{x509.ExtKeyUsageServerAuth},
	}
	if ip := net.ParseIP(host); ip != nil {
		tmpl.IPAddresses = []net.IP{ip}
	} else {
		tmpl.DNSNames = []string{host}
	}
	der, err := x509.CreateCertificate(rand.Reader, tmpl, ca.Cert, &key.PublicKey, ca.Key)
	if err != nil {
		return tls.Certificate{}, nil, fmt.Errorf("sign leaf certificate: %w", err)
	}
	certPEM := pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: der})
	keyDER, err := x509.MarshalECPrivateKey(key)
	if err != nil {
		return tls.Certificate{}, nil, fmt.Errorf("marshal leaf key: %w", err)
	}
	keyPEM := pem.EncodeToMemory(&pem.Block{Type: "EC PRIVATE KEY", Bytes: keyDER})
	tlsCert, err := tls.X509KeyPair(certPEM, keyPEM)
	if err != nil {
		return tls.Certificate{}, nil, fmt.Errorf("load leaf keypair: %w", err)
	}
	entry := &leafEntry{
		host:      host,
		notAfter:  tmpl.NotAfter,
		tlsCert:   tlsCert,
		certPEM:   certPEM,
		privateTo: key,
	}
	return tlsCert, entry, nil
}

func randSerial() (*big.Int, error) {
	limit := new(big.Int).Lsh(big.NewInt(1), 128)
	n, err := rand.Int(rand.Reader, limit)
	if err != nil {
		return nil, fmt.Errorf("generate serial: %w", err)
	}
	return n, nil
}

// LeafCacheLen reports how many host leaf certificates are cached.
func (ca *CertificateAuthority) LeafCacheLen() int {
	ca.mu.Lock()
	defer ca.mu.Unlock()
	return len(ca.entries)
}
