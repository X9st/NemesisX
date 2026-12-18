// Command nemesis-node is the single static binary for the NemesisX execution
// plane: Runner Agent, Deterministic Safety Gateway and Playbook Engine.
//
// Milestone 0 only ships the CLI skeleton and the local admin health endpoint.
// The gRPC session (EstablishSession/UploadEvidence), MITM gateway, sandbox
// and playbook executor land in Milestone 2.
package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/X9st/NemesisX/services/execution-node/internal/buildinfo"
	"github.com/X9st/NemesisX/services/execution-node/internal/config"
	"github.com/X9st/NemesisX/services/execution-node/internal/health"
)

func main() {
	var (
		mode        = flag.String("mode", envOr("NEMESIS_MODE", string(config.ModeAll)), "run mode: all | runner | gateway")
		healthAddr  = flag.String("health-addr", envOr("NEMESIS_HEALTH_ADDR", "127.0.0.1:8081"), "local admin health listen address")
		controlAddr = flag.String("control-plane-addr", envOr("NEMESIS_CONTROL_PLANE_ADDR", "127.0.0.1:7443"), "control plane gRPC endpoint")
		showVersion = flag.Bool("version", false, "print version and exit")
	)
	flag.Parse()

	if *showVersion {
		fmt.Printf("nemesis-node %s\n", buildinfo.Version)
		return
	}

	cfg, err := config.Load(*mode, *healthAddr, *controlAddr)
	if err != nil {
		fmt.Fprintf(os.Stderr, "nemesis-node: %v\n", err)
		os.Exit(2)
	}

	logger := slog.New(slog.NewJSONHandler(os.Stdout, &slog.HandlerOptions{Level: slog.LevelInfo}))
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	srv := health.NewServer(cfg)
	errCh := make(chan error, 1)
	go func() {
		logger.Info("nemesis-node starting",
			"version", buildinfo.Version,
			"mode", cfg.Mode.String(),
			"health_addr", cfg.HealthAddr,
			"control_plane_addr", cfg.ControlPlaneAddr,
		)
		if serveErr := srv.ListenAndServe(); serveErr != nil && !errors.Is(serveErr, http.ErrServerClosed) {
			errCh <- serveErr
		}
	}()

	exitCode := 0
	select {
	case <-ctx.Done():
		logger.Info("shutdown signal received")
	case serveErr := <-errCh:
		logger.Error("health server failed", "error", serveErr)
		exitCode = 1
	}

	shutdownCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if shutdownErr := srv.Shutdown(shutdownCtx); shutdownErr != nil {
		logger.Error("graceful shutdown failed", "error", shutdownErr)
		exitCode = 1
	}
	logger.Info("nemesis-node stopped")
	if exitCode != 0 {
		os.Exit(exitCode)
	}
}

func envOr(key, fallback string) string {
	if value, ok := os.LookupEnv(key); ok && value != "" {
		return value
	}
	return fallback
}
