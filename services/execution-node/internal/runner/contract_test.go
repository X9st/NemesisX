package runner

import (
	"testing"

	runnerv1 "github.com/X9st/NemesisX/services/execution-node/gen/runner/v1"
)

// TestGeneratedContractMatchesSpec verifies that buf generate produced the
// expected Go stubs from proto/runner/v1/runner.proto.
func TestGeneratedContractMatchesSpec(t *testing.T) {
	if got, want := runnerv1.RunnerControlService_ServiceDesc.ServiceName, "nemesisx.runner.v1.RunnerControlService"; got != want {
		t.Fatalf("service name = %q, want %q", got, want)
	}

	wantMethods := map[string]string{
		"EnrollRunner":     runnerv1.RunnerControlService_EnrollRunner_FullMethodName,
		"EstablishSession": runnerv1.RunnerControlService_EstablishSession_FullMethodName,
		"UploadEvidence":   runnerv1.RunnerControlService_UploadEvidence_FullMethodName,
	}
	for rpc, fullMethod := range wantMethods {
		if fullMethod == "" {
			t.Errorf("rpc %s has empty full method name", rpc)
		}
	}

	if got := len(runnerv1.RunnerControlService_ServiceDesc.Methods); got != 1 {
		t.Errorf("unary rpc count = %d, want 1 (EnrollRunner)", got)
	}
	if got := len(runnerv1.RunnerControlService_ServiceDesc.Streams); got != 2 {
		t.Errorf("streaming rpc count = %d, want 2 (EstablishSession, UploadEvidence)", got)
	}
}
