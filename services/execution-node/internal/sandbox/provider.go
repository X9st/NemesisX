// Package sandbox defines the SandboxProvider abstraction used to run tools
// and scripts inside isolated containers whose traffic is forced through the
// SafetyGateway proxy.
package sandbox

import (
	"context"
	"fmt"
	"strings"
	"time"
)

// Provider names.
const (
	RuntimeDocker = "docker"
	RuntimePodman = "podman"
)

// Default resource limits (docs/04 §4.3).
const (
	DefaultCPU         = 1.0
	DefaultMemoryMB    = 512
	DefaultPIDsLimit   = 128
	DefaultTTL         = 120 * time.Second
	DefaultImage       = "alpine:3.20"
	ContainerCAPath    = "/etc/nemesisx/ca.pem"
	ContainerCAPEMPath = "/tmp/nemesisx-ca.pem"
	ContainerWorkDir   = "/workspace"
)

// RunResult is the terminal outcome of a sandboxed execution.
type RunResult struct {
	TaskID   string
	ExitCode int
	Stdout   string
	Stderr   string
	TimedOut bool
	Canceled bool
}

// SandboxSpec describes one sandboxed command execution.
type SandboxSpec struct {
	TaskID          string
	Image           string
	Command         []string
	GatewayProxyURL string
	CACertHostPath  string
	CACertPEM       string
	WorkspaceDir    string
	CPU             float64
	MemoryMB        int
	PIDsLimit       int
	TTL             time.Duration
	ExtraEnv        map[string]string
}

// Normalized returns a copy of spec with defaults applied.
func (s SandboxSpec) Normalized() SandboxSpec {
	out := s
	if out.Image == "" {
		out.Image = DefaultImage
	}
	if out.CPU <= 0 {
		out.CPU = DefaultCPU
	}
	if out.MemoryMB <= 0 {
		out.MemoryMB = DefaultMemoryMB
	}
	if out.PIDsLimit <= 0 {
		out.PIDsLimit = DefaultPIDsLimit
	}
	if out.TTL <= 0 {
		out.TTL = DefaultTTL
	}
	return out
}

// OutputHandler receives streaming stdout/stderr lines.
type OutputHandler func(stream string, text string)

// SandboxProvider abstracts container runtimes (Docker / Podman / gVisor).
type SandboxProvider interface {
	// Run executes spec until completion, timeout or cancellation.
	Run(ctx context.Context, spec SandboxSpec, onOutput OutputHandler) (*RunResult, error)
	// Cancel force-kills the container associated with taskID.
	Cancel(ctx context.Context, taskID string) error
	// Name identifies the runtime driver.
	Name() string
}

// ProxyEnvironment builds the environment variables that force every tool
// inside the sandbox through the gateway and trust its MITM root CA.
func ProxyEnvironment(proxyURL string, caContainerPath string) map[string]string {
	if caContainerPath == "" {
		caContainerPath = ContainerCAPath
	}
	env := map[string]string{
		"HTTP_PROXY":          proxyURL,
		"HTTPS_PROXY":         proxyURL,
		"ALL_PROXY":           proxyURL,
		"http_proxy":          proxyURL,
		"https_proxy":         proxyURL,
		"all_proxy":           proxyURL,
		"NO_PROXY":            "localhost,127.0.0.1",
		"no_proxy":            "localhost,127.0.0.1",
		"SSL_CERT_FILE":       caContainerPath,
		"NODE_EXTRA_CA_CERTS": caContainerPath,
		"REQUESTS_CA_BUNDLE":  caContainerPath,
		"CURL_CA_BUNDLE":      caContainerPath,
	}
	return env
}

// SanitizeTaskID converts an arbitrary task id into a safe container name
// fragment (lowercase alphanumeric and dashes, max 40 chars).
func SanitizeTaskID(taskID string) string {
	var b strings.Builder
	for _, r := range strings.ToLower(taskID) {
		if (r >= 'a' && r <= 'z') || (r >= '0' && r <= '9') {
			b.WriteRune(r)
		} else {
			b.WriteByte('-')
		}
	}
	out := strings.Trim(b.String(), "-")
	for strings.Contains(out, "--") {
		out = strings.ReplaceAll(out, "--", "-")
	}
	if out == "" {
		out = "task"
	}
	if len(out) > 40 {
		out = strings.Trim(out[:40], "-")
	}
	return out
}

// ValidateSpec checks mandatory fields before touching a runtime.
func ValidateSpec(spec SandboxSpec) error {
	if strings.TrimSpace(spec.TaskID) == "" {
		return fmt.Errorf("sandbox spec requires task_id")
	}
	if len(spec.Command) == 0 {
		return fmt.Errorf("sandbox spec requires a command")
	}
	if strings.TrimSpace(spec.GatewayProxyURL) == "" {
		return fmt.Errorf("sandbox spec requires a SafetyGateway proxy URL")
	}
	return nil
}
