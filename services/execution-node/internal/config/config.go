// Package config defines the runtime configuration of nemesis-node.
package config

import (
	"fmt"
	"strings"
)

// Mode selects which subsystems nemesis-node runs in a single process.
type Mode string

const (
	// ModeAll runs Runner Agent, SafetyGateway and Playbook Engine together.
	ModeAll Mode = "all"
	// ModeRunner runs only the Runner Agent.
	ModeRunner Mode = "runner"
	// ModeGateway runs only the SafetyGateway outbound proxy.
	ModeGateway Mode = "gateway"
)

// Config is the validated runtime configuration for nemesis-node.
type Config struct {
	Mode             Mode
	HealthAddr       string
	ControlPlaneAddr string
}

// Valid reports whether the mode is one of the supported runtime modes.
func (m Mode) Valid() bool {
	switch m {
	case ModeAll, ModeRunner, ModeGateway:
		return true
	default:
		return false
	}
}

// String implements fmt.Stringer.
func (m Mode) String() string {
	return string(m)
}

// Load validates the raw CLI/env values and fills defaults.
func Load(mode, healthAddr, controlPlaneAddr string) (Config, error) {
	normalized := Mode(strings.ToLower(strings.TrimSpace(mode)))
	if !normalized.Valid() {
		return Config{}, fmt.Errorf("invalid mode %q: must be one of all, runner, gateway", mode)
	}

	health := strings.TrimSpace(healthAddr)
	if health == "" {
		health = "127.0.0.1:8081"
	}

	controlPlane := strings.TrimSpace(controlPlaneAddr)
	if controlPlane == "" {
		controlPlane = "127.0.0.1:7443"
	}

	if strings.ContainsAny(health, " \t\r\n") {
		return Config{}, fmt.Errorf("invalid health address %q: must not contain whitespace", healthAddr)
	}

	return Config{
		Mode:             normalized,
		HealthAddr:       health,
		ControlPlaneAddr: controlPlane,
	}, nil
}
