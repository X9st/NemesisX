package sandbox

import (
	"context"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
	"time"
)

func TestBuildRunArgsEnforcesIsolationAndProxy(t *testing.T) {
	spec := SandboxSpec{
		TaskID:          "Task/With Weird_Chars!!",
		Image:           "alpine:3.20",
		Command:         []string{"curl", "-sS", "https://example.com"},
		GatewayProxyURL: "http://host.docker.internal:8080",
		CACertHostPath:  "/state/gateway-ca.crt",
		WorkspaceDir:    "/tmp/ws",
		CPU:             2,
		MemoryMB:        256,
		PIDsLimit:       64,
		TTL:             30 * time.Second,
		ExtraEnv:        map[string]string{"TASK_ID": "abc"},
	}
	args := BuildRunArgs(spec, RuntimeDocker, "runsc")
	joined := strings.Join(args, " ")

	required := []string{
		"run", "--rm", "--name", "nemesisx-sbx-task-with-weird-chars-",
		"--cpus 2", "--memory 256m", "--pids-limit 64",
		"--read-only", "--tmpfs /tmp:rw,noexec,nosuid,size=64m",
		"--runtime runsc",
		"--add-host host.docker.internal:host-gateway",
		"HTTP_PROXY=http://host.docker.internal:8080",
		"HTTPS_PROXY=http://host.docker.internal:8080",
		"ALL_PROXY=http://host.docker.internal:8080",
		"SSL_CERT_FILE=" + ContainerCAPath,
		"NODE_EXTRA_CA_CERTS=" + ContainerCAPath,
		"-v /state/gateway-ca.crt:" + ContainerCAPath + ":ro",
		"-v /tmp/ws:/workspace:rw",
		"-w /workspace",
		"-e TASK_ID=abc",
	}
	for _, needle := range required {
		if !strings.Contains(joined, needle) {
			t.Errorf("run args missing %q\nargs: %s", needle, joined)
		}
	}
	if args[len(args)-4] != "alpine:3.20" {
		t.Errorf("image should precede command, tail=%v", args[len(args)-4:])
	}
	if !strings.Contains(joined, "runsc") {
		t.Error("gVisor runtime class / OCI runtime must be passed")
	}
}

func TestBuildRunArgsDefaults(t *testing.T) {
	args := BuildRunArgs(SandboxSpec{
		TaskID:          "task-1",
		Command:         []string{"id"},
		GatewayProxyURL: "http://127.0.0.1:8080",
	}, RuntimePodman, "")
	joined := strings.Join(args, " ")
	for _, needle := range []string{"--cpus 1", "--memory 512m", "--pids-limit 128", "--read-only", DefaultImage} {
		if !strings.Contains(joined, needle) {
			t.Errorf("default args missing %q: %s", needle, joined)
		}
	}
	if strings.Contains(joined, "--runtime") {
		t.Error("runtime flag must be omitted when no runtime class configured")
	}
}

func TestProxyEnvironmentCoversCommonToolchains(t *testing.T) {
	env := ProxyEnvironment("http://host.docker.internal:8080", "")
	for _, key := range []string{
		"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy",
		"SSL_CERT_FILE", "NODE_EXTRA_CA_CERTS", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE",
	} {
		if env[key] == "" {
			t.Errorf("env %s missing", key)
		}
	}
	if env["SSL_CERT_FILE"] != ContainerCAPath {
		t.Errorf("SSL_CERT_FILE = %q, want %q", env["SSL_CERT_FILE"], ContainerCAPath)
	}
	if env["NO_PROXY"] != "localhost,127.0.0.1" {
		t.Errorf("NO_PROXY = %q", env["NO_PROXY"])
	}
}

func TestSanitizeTaskID(t *testing.T) {
	cases := map[string]string{
		"abc-123":               "abc-123",
		"Task/With Weird!":      "task-with-weird",
		"---":                   "task",
		strings.Repeat("A", 80): strings.Repeat("a", 40),
	}
	for in, want := range cases {
		if got := SanitizeTaskID(in); got != want {
			t.Errorf("SanitizeTaskID(%q) = %q, want %q", in, got, want)
		}
	}
}

func TestValidateSpec(t *testing.T) {
	valid := SandboxSpec{TaskID: "t1", Command: []string{"id"}, GatewayProxyURL: "http://host.docker.internal:8080"}
	if err := ValidateSpec(valid); err != nil {
		t.Fatalf("valid spec rejected: %v", err)
	}
	noTask := valid
	noTask.TaskID = ""
	if err := ValidateSpec(noTask); err == nil {
		t.Error("missing task id must fail validation")
	}
	noCmd := valid
	noCmd.Command = nil
	if err := ValidateSpec(noCmd); err == nil {
		t.Error("missing command must fail validation")
	}
	noProxy := valid
	noProxy.GatewayProxyURL = ""
	if err := ValidateSpec(noProxy); err == nil {
		t.Error("missing gateway proxy must fail validation")
	}
}

func TestCLIProviderValidatesBeforeExec(t *testing.T) {
	provider := NewCLIProvider(CLIConfig{Binary: "definitely-not-a-binary"})
	_, err := provider.Run(context.Background(), SandboxSpec{TaskID: "t1", GatewayProxyURL: "http://x"}, nil)
	if err == nil {
		t.Fatal("expected validation error for missing command")
	}
	if err := provider.Cancel(context.Background(), "unknown-task"); err != nil {
		t.Errorf("cancel unknown task should be a no-op, got %v", err)
	}
	if provider.ActiveCount() != 0 {
		t.Errorf("active sandboxes = %d, want 0", provider.ActiveCount())
	}
	if provider.Name() != "definitely-not-a-binary" {
		t.Errorf("name = %q", provider.Name())
	}
}

func TestCLIProviderRunResolvesContainerNameAndCompletes(t *testing.T) {
	dir := t.TempDir()
	scriptName := "fake-runtime.sh"
	scriptBody := "#!/bin/sh\nexit 0\n"
	if runtime.GOOS == "windows" {
		scriptName = "fake-runtime.cmd"
		scriptBody = "@echo off\r\nexit /b 0\r\n"
	}
	script := filepath.Join(dir, scriptName)
	if err := os.WriteFile(script, []byte(scriptBody), 0o755); err != nil {
		t.Fatalf("write fake runtime: %v", err)
	}
	provider := NewCLIProvider(CLIConfig{Binary: script})
	spec := SandboxSpec{
		TaskID:          "task-cli-1",
		Command:         []string{"echo", "hello"},
		GatewayProxyURL: "http://host.docker.internal:8080",
	}
	result, err := provider.Run(context.Background(), spec, nil)
	if err != nil {
		t.Fatalf("Run() returned error: %v", err)
	}
	if result == nil || result.ExitCode != 0 {
		t.Fatalf("unexpected result: %+v", result)
	}
	if provider.ActiveCount() != 0 {
		t.Errorf("active sandboxes = %d, want 0", provider.ActiveCount())
	}
}

func TestBuildRunArgsEmbedsGatewayCAWhenPEMProvided(t *testing.T) {
	spec := SandboxSpec{
		TaskID:          "task-pem",
		Command:         []string{"curl", "-sS", "https://example.com/"},
		GatewayProxyURL: "http://host.docker.internal:18090",
		CACertPEM:       "-----BEGIN CERTIFICATE-----\nTEST\n-----END CERTIFICATE-----\n",
	}
	args := BuildRunArgs(spec, RuntimeDocker, "")
	joined := strings.Join(args, " ")
	if strings.Contains(joined, "/etc/nemesisx/ca.pem:ro") {
		t.Fatalf("PEM mode must not bind-mount CA file: %s", joined)
	}
	if !strings.Contains(joined, "NEMESIS_GATEWAY_CA_B64=") {
		t.Fatalf("PEM mode missing base64 CA env: %s", joined)
	}
	if !strings.Contains(joined, "SSL_CERT_FILE="+ContainerCAPEMPath) {
		t.Fatalf("PEM mode SSL_CERT_FILE not pointed to tmpfs: %s", joined)
	}
	if !strings.Contains(joined, "--entrypoint /bin/sh") {
		t.Fatalf("PEM mode should wrap command entrypoint: %s", joined)
	}
}
