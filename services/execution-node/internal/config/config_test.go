package config

import "testing"

func TestLoadDefaults(t *testing.T) {
	cfg, err := Load("ALL", "", "")
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if cfg.Mode != ModeAll {
		t.Errorf("mode = %q, want %q", cfg.Mode, ModeAll)
	}
	if cfg.HealthAddr != "127.0.0.1:8081" {
		t.Errorf("health addr = %q, want default", cfg.HealthAddr)
	}
	if cfg.ControlPlaneAddr != "127.0.0.1:7443" {
		t.Errorf("control plane addr = %q, want default", cfg.ControlPlaneAddr)
	}
}

func TestLoadRejectsUnknownMode(t *testing.T) {
	if _, err := Load("gateway-only", "127.0.0.1:8081", ""); err == nil {
		t.Fatal("expected error for unknown mode")
	}
}

func TestLoadRejectsWhitespaceHealthAddr(t *testing.T) {
	if _, err := Load("runner", "127.0.0.1:8081 bad", ""); err == nil {
		t.Fatal("expected error for invalid health address")
	}
}

func TestModeValid(t *testing.T) {
	for _, mode := range []Mode{ModeAll, ModeRunner, ModeGateway} {
		if !mode.Valid() {
			t.Errorf("mode %q should be valid", mode)
		}
	}
	if Mode("bogus").Valid() {
		t.Error("bogus mode should be invalid")
	}
}
