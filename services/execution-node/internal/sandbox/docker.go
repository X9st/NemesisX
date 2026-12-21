package sandbox

import (
	"bufio"
	"context"
	"encoding/base64"
	"errors"
	"fmt"
	"io"
	"os/exec"
	"strings"
	"sync"
	"time"
)

// CLIConfig configures the Docker/Podman CLI driver.
type CLIConfig struct {
	Binary       string // "docker" or "podman"; defaults to docker
	RuntimeClass string // optional OCI runtime, e.g. "runsc" for gVisor
}

// CLIProvider runs sandboxes through the docker/podman CLI with hard resource
// limits, a read-only root filesystem and forced gateway proxy environment.
type CLIProvider struct {
	binary       string
	runtimeClass string

	mu     sync.Mutex
	active map[string]*activeSandbox
}

type activeSandbox struct {
	container string
	cancel    context.CancelFunc
}

// NewCLIProvider builds a Docker/Podman sandbox provider.
func NewCLIProvider(cfg CLIConfig) *CLIProvider {
	binary := cfg.Binary
	if binary == "" {
		binary = RuntimeDocker
	}
	return &CLIProvider{
		binary:       binary,
		runtimeClass: cfg.RuntimeClass,
		active:       make(map[string]*activeSandbox),
	}
}

// Name implements SandboxProvider.
func (p *CLIProvider) Name() string { return p.binary }

// BuildRunArgs renders the runtime arguments for a sandboxed execution.
// Exported for deterministic unit testing of isolation flags.
func BuildRunArgs(spec SandboxSpec, binary string, runtimeClass string) []string {
	spec = spec.Normalized()
	containerName := fmt.Sprintf("nemesisx-sbx-%s-%d", SanitizeTaskID(spec.TaskID), time.Now().UnixNano())

	args := []string{
		"run", "--rm",
		"--name", containerName,
		"--cpus", fmt.Sprintf("%g", spec.CPU),
		"--memory", fmt.Sprintf("%dm", spec.MemoryMB),
		"--pids-limit", fmt.Sprintf("%d", spec.PIDsLimit),
		"--read-only",
		"--tmpfs", "/tmp:rw,noexec,nosuid,size=64m",
		// Bridge network + host gateway alias: containers reach the
		// SafetyGateway on the host while all tools are forced through proxy
		// environment variables below.
		"--add-host", "host.docker.internal:host-gateway",
	}
	if runtimeClass != "" {
		args = append(args, "--runtime", runtimeClass)
	}
	caContainerPath := ContainerCAPath
	if spec.CACertPEM != "" {
		caContainerPath = ContainerCAPEMPath
	}
	env := ProxyEnvironment(spec.GatewayProxyURL, caContainerPath)
	for key, value := range env {
		args = append(args, "-e", key+"="+value)
	}
	for key, value := range spec.ExtraEnv {
		args = append(args, "-e", key+"="+value)
	}
	if spec.CACertPEM != "" {
		encoded := base64.StdEncoding.EncodeToString([]byte(spec.CACertPEM))
		args = append(args, "-e", "NEMESIS_GATEWAY_CA_B64="+encoded)
	} else if spec.CACertHostPath != "" {
		args = append(args, "-v", spec.CACertHostPath+":"+ContainerCAPath+":ro")
	}
	if spec.WorkspaceDir != "" {
		args = append(args, "-v", spec.WorkspaceDir+":"+ContainerWorkDir+":rw", "-w", ContainerWorkDir)
	}
	if spec.CACertPEM != "" {
		// Root filesystem is read-only; decode the gateway CA into the /tmp tmpfs
		// before exec'ing the tool so HTTPS clients trust the SafetyGateway proxy.
		script := `printf %s "$NEMESIS_GATEWAY_CA_B64" | base64 -d > ` +
			ContainerCAPEMPath + ` && exec "$@"`
		args = append(args, "--entrypoint", "/bin/sh", spec.Image, "-c", script, "sh")
		args = append(args, spec.Command...)
		return args
	}
	args = append(args, spec.Image)
	args = append(args, spec.Command...)
	return args
}

// Run executes the sandbox container, streaming output lines to onOutput.
func (p *CLIProvider) Run(ctx context.Context, spec SandboxSpec, onOutput OutputHandler) (*RunResult, error) {
	if err := ValidateSpec(spec); err != nil {
		return nil, err
	}
	spec = spec.Normalized()

	runCtx, cancel := context.WithTimeout(ctx, spec.TTL)
	defer cancel()
	args := BuildRunArgs(spec, p.binary, p.runtimeClass)
	if len(args) < 4 || args[2] != "--name" {
		return nil, errors.New("internal error: container name not found in run args")
	}
	containerName := args[3] // "run --rm --name <name> ..."

	cmd := exec.CommandContext(runCtx, p.binary, args...)
	stdoutPipe, err := cmd.StdoutPipe()
	if err != nil {
		return nil, fmt.Errorf("sandbox stdout pipe: %w", err)
	}
	stderrPipe, err := cmd.StderrPipe()
	if err != nil {
		return nil, fmt.Errorf("sandbox stderr pipe: %w", err)
	}
	if err := cmd.Start(); err != nil {
		return nil, fmt.Errorf("start %s: %w", p.binary, err)
	}

	p.mu.Lock()
	p.active[spec.TaskID] = &activeSandbox{container: containerName, cancel: cancel}
	p.mu.Unlock()
	defer func() {
		p.mu.Lock()
		delete(p.active, spec.TaskID)
		p.mu.Unlock()
	}()

	result := &RunResult{TaskID: spec.TaskID}
	var stdoutBuf, stderrBuf strings.Builder
	var wg sync.WaitGroup
	readStream := func(reader io.Reader, stream string, target *strings.Builder) {
		defer wg.Done()
		scanner := bufio.NewScanner(reader)
		scanner.Buffer(make([]byte, 0, 64*1024), 1024*1024)
		for scanner.Scan() {
			line := scanner.Text() + "\n"
			target.WriteString(line)
			if onOutput != nil {
				onOutput(stream, line)
			}
		}
	}
	wg.Add(2)
	go readStream(stdoutPipe, "stdout", &stdoutBuf)
	go readStream(stderrPipe, "stderr", &stderrBuf)
	waitErr := cmd.Wait()
	wg.Wait()

	result.Stdout = stdoutBuf.String()
	result.Stderr = stderrBuf.String()
	if errors.Is(runCtx.Err(), context.DeadlineExceeded) && ctx.Err() == nil {
		result.TimedOut = true
		result.ExitCode = -1
		_ = p.Cancel(context.Background(), spec.TaskID)
		return result, nil
	}
	if ctx.Err() != nil {
		result.Canceled = true
		result.ExitCode = -1
		_ = p.Cancel(context.Background(), spec.TaskID)
		return result, nil
	}
	if waitErr == nil {
		result.ExitCode = 0
		return result, nil
	}
	var exitErr *exec.ExitError
	if errors.As(waitErr, &exitErr) {
		result.ExitCode = exitErr.ExitCode()
		return result, nil
	}
	return result, fmt.Errorf("sandbox wait failed: %w", waitErr)
}

// Cancel force-removes the container for taskID and cancels its context.
func (p *CLIProvider) Cancel(ctx context.Context, taskID string) error {
	p.mu.Lock()
	active, ok := p.active[taskID]
	p.mu.Unlock()
	if !ok {
		return nil
	}
	active.cancel()
	killCtx, cancel := context.WithTimeout(ctx, 10*time.Second)
	defer cancel()
	kill := exec.CommandContext(killCtx, p.binary, "kill", active.container)
	if err := kill.Run(); err != nil {
		// Fall back to forceful remove; container may already be exiting.
		remove := exec.CommandContext(killCtx, p.binary, "rm", "-f", active.container)
		if removeErr := remove.Run(); removeErr != nil {
			return fmt.Errorf("cancel sandbox %s: %w", active.container, err)
		}
	}
	return nil
}

// ActiveCount reports the number of sandboxes currently running.
func (p *CLIProvider) ActiveCount() int {
	p.mu.Lock()
	defer p.mu.Unlock()
	return len(p.active)
}
