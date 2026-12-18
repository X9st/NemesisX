// Command nemesis-node is the single static binary for the NemesisX execution
// plane: Runner Agent (outbound mTLS gRPC), Deterministic Safety Gateway
// (HTTPS MITM proxy with four physical guard layers), container Sandbox and
// the 0-Token Playbook replay engine.
package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"log/slog"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"syscall"
	"time"

	"github.com/X9st/NemesisX/services/execution-node/internal/buildinfo"
	"github.com/X9st/NemesisX/services/execution-node/internal/config"
	"github.com/X9st/NemesisX/services/execution-node/internal/gateway"
	"github.com/X9st/NemesisX/services/execution-node/internal/health"
	"github.com/X9st/NemesisX/services/execution-node/internal/replay"
	"github.com/X9st/NemesisX/services/execution-node/internal/runner"
	"github.com/X9st/NemesisX/services/execution-node/internal/sandbox"
)

type cliOptions struct {
	mode              string
	healthAddr        string
	controlPlaneAddr  string
	caCert            string
	stateDir          string
	bootstrapToken    string
	runnerName        string
	labels            string
	heartbeatInterval time.Duration
	gatewayAddr       string
	gatewayPublicURL  string
	sandboxRuntime    string
	sandboxRuntimeCls string
	sandboxImage      string
	sandboxProxyURL   string
	showVersion       bool
}

func parseFlags() cliOptions {
	hostname, _ := os.Hostname()
	if hostname == "" {
		hostname = "nemesis-node"
	}
	var opts cliOptions
	flag.StringVar(&opts.mode, "mode", envOr("NEMESIS_MODE", string(config.ModeAll)), "run mode: all | runner | gateway")
	flag.StringVar(&opts.healthAddr, "health-addr", envOr("NEMESIS_HEALTH_ADDR", "127.0.0.1:8081"), "local admin health listen address")
	flag.StringVar(&opts.controlPlaneAddr, "control-plane-addr", envOr("NEMESIS_CONTROL_PLANE_ADDR", "127.0.0.1:7443"), "control plane gRPC endpoint")
	flag.StringVar(&opts.caCert, "ca-cert", envOr("NEMESIS_CA_CERT", ""), "control plane CA certificate PEM used to verify the gRPC endpoint")
	flag.StringVar(&opts.stateDir, "state-dir", envOr("NEMESIS_STATE_DIR", "./state"), "directory for node certificates and gateway CA")
	flag.StringVar(&opts.bootstrapToken, "bootstrap-token", envOr("NEMESIS_BOOTSTRAP_TOKEN", ""), "one-time bootstrap token for first enrollment")
	flag.StringVar(&opts.runnerName, "runner-name", envOr("NEMESIS_RUNNER_NAME", hostname), "runner display name")
	flag.StringVar(&opts.labels, "labels", envOr("NEMESIS_LABELS", ""), "comma separated labels, e.g. zone=intranet,region=ap-east,cap=docker")
	flag.DurationVar(&opts.heartbeatInterval, "heartbeat-interval", 10*time.Second, "runner heartbeat interval")
	flag.StringVar(&opts.gatewayAddr, "gateway-addr", envOr("NEMESIS_GATEWAY_ADDR", "127.0.0.1:8080"), "SafetyGateway proxy listen address")
	flag.StringVar(&opts.gatewayPublicURL, "gateway-public-url", envOr("NEMESIS_GATEWAY_PUBLIC_URL", ""), "proxy URL used by local hosts/replay (default derived from --gateway-addr)")
	flag.StringVar(&opts.sandboxRuntime, "sandbox-runtime", envOr("NEMESIS_SANDBOX_RUNTIME", sandbox.RuntimeDocker), "sandbox CLI runtime: docker | podman")
	flag.StringVar(&opts.sandboxRuntimeCls, "sandbox-runtime-class", envOr("NEMESIS_SANDBOX_RUNTIME_CLASS", ""), "optional OCI runtime for gVisor (e.g. runsc)")
	flag.StringVar(&opts.sandboxImage, "sandbox-image", envOr("NEMESIS_SANDBOX_IMAGE", sandbox.DefaultImage), "default container image for execute_tool")
	flag.StringVar(&opts.sandboxProxyURL, "sandbox-proxy-url", envOr("NEMESIS_SANDBOX_PROXY_URL", ""), "proxy URL reachable from inside sandbox containers")
	flag.BoolVar(&opts.showVersion, "version", false, "print version and exit")
	flag.Parse()
	return opts
}

func main() {
	opts := parseFlags()
	if opts.showVersion {
		fmt.Printf("nemesis-node %s\n", buildinfo.Version)
		return
	}

	cfg, err := config.Load(opts.mode, opts.healthAddr, opts.controlPlaneAddr)
	if err != nil {
		fmt.Fprintf(os.Stderr, "nemesis-node: %v\n", err)
		os.Exit(2)
	}
	logger := slog.New(slog.NewJSONHandler(os.Stdout, &slog.HandlerOptions{Level: slog.LevelInfo}))

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	stateDir := opts.stateDir
	if err := os.MkdirAll(stateDir, 0o700); err != nil {
		logger.Error("create state dir failed", "error", err)
		os.Exit(1)
	}
	ca, err := gateway.LoadOrCreateCA(stateDir)
	if err != nil {
		logger.Error("load gateway CA failed", "error", err)
		os.Exit(1)
	}
	gatewayCAPath := filepath.Join(stateDir, "gateway-ca.crt")

	gw := gateway.New(ca, gateway.WithLogger(logger))
	defer gw.Close()

	healthSrv := health.NewServer(cfg)
	healthErrCh := make(chan error, 1)
	go func() {
		logger.Info("nemesis-node starting",
			"version", buildinfo.Version,
			"mode", cfg.Mode.String(),
			"health_addr", cfg.HealthAddr,
			"gateway_addr", opts.gatewayAddr,
			"control_plane_addr", cfg.ControlPlaneAddr,
		)
		if serveErr := healthSrv.ListenAndServe(); serveErr != nil && !errors.Is(serveErr, http.ErrServerClosed) {
			healthErrCh <- serveErr
		}
	}()

	var gatewayServer *http.Server
	if cfg.Mode == config.ModeAll || cfg.Mode == config.ModeGateway {
		listener, listenErr := net.Listen("tcp", opts.gatewayAddr)
		if listenErr != nil {
			logger.Error("gateway listen failed", "addr", opts.gatewayAddr, "error", listenErr)
			os.Exit(1)
		}
		gatewayServer = &http.Server{
			Handler:           gw,
			ReadHeaderTimeout: 10 * time.Second,
		}
		go func() {
			logger.Info("SafetyGateway proxy listening", "addr", listener.Addr().String(), "ca_file", gatewayCAPath)
			if serveErr := gatewayServer.Serve(listener); serveErr != nil && !errors.Is(serveErr, http.ErrServerClosed) {
				logger.Error("gateway server failed", "error", serveErr)
			}
		}()
	}

	runnerErrCh := make(chan error, 1)
	if cfg.Mode == config.ModeAll || cfg.Mode == config.ModeRunner {
		hostProxyURL := opts.gatewayPublicURL
		if hostProxyURL == "" {
			hostProxyURL = "http://" + dialableAddr(opts.gatewayAddr)
		}
		proxyURL, parseErr := url.Parse(hostProxyURL)
		if parseErr != nil {
			logger.Error("invalid gateway proxy URL", "url", hostProxyURL, "error", parseErr)
			os.Exit(2)
		}
		executor, execErr := replay.NewExecutor(replay.Options{
			ProxyURL:  proxyURL,
			RootCAPEM: ca.CertPEM,
			Timeout:   30 * time.Second,
		})
		if execErr != nil {
			logger.Error("create replay executor failed", "error", execErr)
			os.Exit(1)
		}
		sandboxProxyURL := opts.sandboxProxyURL
		if sandboxProxyURL == "" {
			sandboxProxyURL = "http://host.docker.internal:" + portOf(opts.gatewayAddr)
		}
		sandboxProvider := sandbox.NewCLIProvider(sandbox.CLIConfig{
			Binary:       opts.sandboxRuntime,
			RuntimeClass: opts.sandboxRuntimeCls,
		})
		handler, handlerErr := runner.NewLocalHandler(runner.LocalHandlerConfig{
			Gateway:         gw,
			Executor:        executor,
			Sandbox:         sandboxProvider,
			SandboxImage:    opts.sandboxImage,
			SandboxProxyURL: sandboxProxyURL,
			SandboxCAPath:   gatewayCAPath,
			ProxyURL:        hostProxyURL,
			GatewayCAPEM:    ca.CertPEM,
			Logger:          logger,
		})
		if handlerErr != nil {
			logger.Error("create local handler failed", "error", handlerErr)
			os.Exit(1)
		}
		gw.SetSink(handler)

		caCertPath := opts.caCert
		if caCertPath == "" {
			caCertPath = filepath.Join(stateDir, "control-plane-ca.pem")
		}
		agent := runner.NewAgent(runner.Config{
			ControlPlaneAddr:  cfg.ControlPlaneAddr,
			CACertPath:        caCertPath,
			StateDir:          stateDir,
			BootstrapToken:    opts.bootstrapToken,
			RunnerName:        opts.runnerName,
			Labels:            parseLabels(opts.labels),
			AgentVersion:      buildinfo.Version,
			HeartbeatInterval: opts.heartbeatInterval,
			GatewayAddr:       dialableAddr(opts.gatewayAddr),
			Handler:           handler,
			Logger:            logger,
		})
		go func() { runnerErrCh <- agent.Run(ctx) }()
	}

	exitCode := 0
	select {
	case <-ctx.Done():
		logger.Info("shutdown signal received")
	case serveErr := <-healthErrCh:
		logger.Error("health server failed", "error", serveErr)
		exitCode = 1
	case runErr := <-runnerErrCh:
		if runErr != nil {
			logger.Error("runner agent stopped", "error", runErr)
			exitCode = 1
		}
	}

	shutdownCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if gatewayServer != nil {
		_ = gatewayServer.Shutdown(shutdownCtx)
	}
	if shutdownErr := healthSrv.Shutdown(shutdownCtx); shutdownErr != nil {
		logger.Error("graceful shutdown failed", "error", shutdownErr)
		exitCode = 1
	}
	logger.Info("nemesis-node stopped")
	if exitCode != 0 {
		os.Exit(exitCode)
	}
}

func parseLabels(raw string) map[string]string {
	labels := map[string]string{}
	for _, pair := range strings.Split(raw, ",") {
		pair = strings.TrimSpace(pair)
		if pair == "" {
			continue
		}
		key, value, found := strings.Cut(pair, "=")
		key = strings.TrimSpace(key)
		if key == "" {
			continue
		}
		if !found {
			value = ""
		}
		labels[key] = strings.TrimSpace(value)
	}
	return labels
}

// dialableAddr rewrites wildcard listen addresses to loopback for local use.
func dialableAddr(addr string) string {
	host, port, err := net.SplitHostPort(addr)
	if err != nil {
		return addr
	}
	if host == "" || host == "0.0.0.0" || host == "::" {
		host = "127.0.0.1"
	}
	return net.JoinHostPort(host, port)
}

func portOf(addr string) string {
	_, port, err := net.SplitHostPort(addr)
	if err != nil || port == "" {
		return "8080"
	}
	return port
}

func envOr(key, fallback string) string {
	if value, ok := os.LookupEnv(key); ok && value != "" {
		return value
	}
	return fallback
}
