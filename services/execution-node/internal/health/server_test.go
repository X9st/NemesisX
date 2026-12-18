package health

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/X9st/NemesisX/services/execution-node/internal/config"
)

func TestHealthz(t *testing.T) {
	cfg := config.Config{Mode: config.ModeAll, HealthAddr: "127.0.0.1:8081", ControlPlaneAddr: "127.0.0.1:7443"}
	req := httptest.NewRequest(http.MethodGet, "/healthz", nil)
	rec := httptest.NewRecorder()

	NewHandler(cfg).ServeHTTP(rec, req)

	if rec.Code != http.StatusOK {
		t.Fatalf("status = %d, want 200", rec.Code)
	}
	if ct := rec.Header().Get("Content-Type"); ct != "application/json; charset=utf-8" {
		t.Errorf("content-type = %q", ct)
	}

	var body Status
	if err := json.Unmarshal(rec.Body.Bytes(), &body); err != nil {
		t.Fatalf("decode body: %v", err)
	}
	if body.Status != "ok" || body.Service != "nemesisx-node" || body.Mode != "all" {
		t.Errorf("unexpected body: %+v", body)
	}
}

func TestHealthzRejectsOtherMethods(t *testing.T) {
	cfg := config.Config{Mode: config.ModeGateway, HealthAddr: "127.0.0.1:8081"}
	req := httptest.NewRequest(http.MethodPost, "/healthz", nil)
	rec := httptest.NewRecorder()

	NewHandler(cfg).ServeHTTP(rec, req)

	if rec.Code != http.StatusMethodNotAllowed {
		t.Fatalf("status = %d, want 405", rec.Code)
	}
}
