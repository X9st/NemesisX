package runner

import (
	"context"
	"fmt"
	"log/slog"
	"time"

	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials"

	runnerv1 "github.com/X9st/NemesisX/services/execution-node/gen/runner/v1"
)

// Handler receives control commands and is notified when the session changes.
type Handler interface {
	HandleCommand(ctx context.Context, session *Session, cmd *runnerv1.ControlCommand)
	OnSessionChanged(session *Session)
}

// Config configures the outbound-only mTLS runner agent.
type Config struct {
	ControlPlaneAddr  string
	CACertPath        string
	StateDir          string
	BootstrapToken    string
	RunnerName        string
	Labels            map[string]string
	AgentVersion      string
	HeartbeatInterval time.Duration
	GatewayAddr       string
	Handler           Handler
	Logger            *slog.Logger
}

// Agent maintains the outbound mTLS gRPC session to the control plane.
type Agent struct {
	cfg Config
}

// NewAgent applies defaults to cfg.
func NewAgent(cfg Config) *Agent {
	if cfg.Logger == nil {
		cfg.Logger = slog.Default()
	}
	if cfg.HeartbeatInterval <= 0 {
		cfg.HeartbeatInterval = 10 * time.Second
	}
	if cfg.AgentVersion == "" {
		cfg.AgentVersion = "0.1.0"
	}
	if cfg.RunnerName == "" {
		cfg.RunnerName = "nemesis-node"
	}
	if cfg.Labels == nil {
		cfg.Labels = map[string]string{}
	}
	return &Agent{cfg: cfg}
}

// Run blocks until ctx is cancelled, reconnecting with backoff on failures.
func (a *Agent) Run(ctx context.Context) error {
	backoff := time.Second
	for {
		if ctx.Err() != nil {
			return nil
		}
		err := a.runOnce(ctx)
		if err != nil && ctx.Err() == nil {
			a.cfg.Logger.Warn("runner session ended; will retry", "error", err, "backoff", backoff.String())
		}
		select {
		case <-ctx.Done():
			return nil
		case <-time.After(backoff):
		}
		if backoff < 10*time.Second {
			backoff *= 2
			if backoff > 10*time.Second {
				backoff = 10 * time.Second
			}
		}
	}
}

func (a *Agent) runOnce(ctx context.Context) error {
	creds, err := EnsureCredentials(ctx, EnrollConfig{
		ControlPlaneAddr: a.cfg.ControlPlaneAddr,
		CACertPath:       a.cfg.CACertPath,
		StateDir:         a.cfg.StateDir,
		BootstrapToken:   a.cfg.BootstrapToken,
		RunnerName:       a.cfg.RunnerName,
		Labels:           a.cfg.Labels,
		AgentVersion:     a.cfg.AgentVersion,
	})
	if err != nil {
		return err
	}
	tlsCfg, err := ClientTLSConfig(creds)
	if err != nil {
		return err
	}
	sessionEndpoint := creds.Endpoint
	if sessionEndpoint == "" {
		sessionEndpoint = a.cfg.ControlPlaneAddr
	}
	host, err := hostFromAddr(sessionEndpoint)
	if err != nil {
		return err
	}
	tlsCfg.ServerName = host

	conn, err := grpc.NewClient(
		sessionEndpoint,
		grpc.WithTransportCredentials(credentials.NewTLS(tlsCfg)),
	)
	if err != nil {
		return fmt.Errorf("create control plane client: %w", err)
	}
	defer func() { _ = conn.Close() }()
	client := runnerv1.NewRunnerControlServiceClient(conn)

	sessionCtx, cancel := context.WithCancel(ctx)
	defer cancel()
	stream, err := client.EstablishSession(sessionCtx)
	if err != nil {
		return fmt.Errorf("EstablishSession: %w", err)
	}
	session := newSession(sessionCtx, cancel, creds.RunnerID, client, stream)
	if a.cfg.Handler != nil {
		a.cfg.Handler.OnSessionChanged(session)
	}
	defer func() {
		if a.cfg.Handler != nil {
			a.cfg.Handler.OnSessionChanged(nil)
		}
		session.Close()
	}()

	a.cfg.Logger.Info("runner session established",
		"runner_id", creds.RunnerID,
		"control_plane", sessionEndpoint,
		"labels", a.cfg.Labels,
	)
	go func() { _ = a.heartbeatLoop(session) }()

	for {
		cmd, recvErr := stream.Recv()
		if recvErr != nil {
			if ctx.Err() != nil {
				return nil
			}
			return fmt.Errorf("session recv failed: %w", recvErr)
		}
		if a.cfg.Handler == nil {
			continue
		}
		go a.cfg.Handler.HandleCommand(sessionCtx, session, cmd)
	}
}

func (a *Agent) heartbeatLoop(session *Session) error {
	send := func() error {
		heartbeat := &runnerv1.HeartbeatEvent{
			RunnerName:   a.cfg.RunnerName,
			Labels:       a.cfg.Labels,
			AgentVersion: a.cfg.AgentVersion,
			GatewayAddr:  a.cfg.GatewayAddr,
		}
		return session.SendEvent(&runnerv1.RunnerEvent{
			Payload: &runnerv1.RunnerEvent_Heartbeat{Heartbeat: heartbeat},
		})
	}
	if err := send(); err != nil {
		return err
	}
	ticker := time.NewTicker(a.cfg.HeartbeatInterval)
	defer ticker.Stop()
	for {
		select {
		case <-session.Context().Done():
			return nil
		case <-ticker.C:
			if err := send(); err != nil {
				return err
			}
		}
	}
}
