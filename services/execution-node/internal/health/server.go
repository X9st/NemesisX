// Package health exposes the local admin health endpoint of nemesis-node.
package health

import (
	"encoding/json"
	"net/http"
	"time"

	"github.com/X9st/NemesisX/services/execution-node/internal/buildinfo"
	"github.com/X9st/NemesisX/services/execution-node/internal/config"
)

// Status is the JSON body returned by GET /healthz.
type Status struct {
	Status           string `json:"status"`
	Service          string `json:"service"`
	Version          string `json:"version"`
	Mode             string `json:"mode"`
	ControlPlaneAddr string `json:"control_plane_addr"`
}

// NewHandler builds the admin HTTP handler. Only GET /healthz is served.
func NewHandler(cfg config.Config) http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, _ *http.Request) {
		writeJSON(w, http.StatusOK, Status{
			Status:           "ok",
			Service:          "nemesisx-node",
			Version:          buildinfo.Version,
			Mode:             cfg.Mode.String(),
			ControlPlaneAddr: cfg.ControlPlaneAddr,
		})
	})
	return mux
}

// NewServer wraps NewHandler into a hardened http.Server with timeouts.
func NewServer(cfg config.Config) *http.Server {
	return &http.Server{
		Addr:              cfg.HealthAddr,
		Handler:           NewHandler(cfg),
		ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout:       10 * time.Second,
		WriteTimeout:      10 * time.Second,
		IdleTimeout:       30 * time.Second,
	}
}

func writeJSON(w http.ResponseWriter, status int, payload any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(payload)
}
