package replay

import (
	"context"
	"crypto/tls"
	"crypto/x509"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strings"
	"time"

	"github.com/X9st/NemesisX/services/execution-node/internal/gateway"
)

const maxResponseBodyBytes = 10 << 20

// Input carries per-execution context for template rendering.
type Input struct {
	Target           map[string]string
	Vault            map[string]string
	EngagementID     string
	CheckpointNodeID string
}

// Options configures a replay Executor. All traffic is forced through the
// SafetyGateway proxy identified by ProxyURL and trusted via RootCAPEM.
type Options struct {
	ProxyURL  *url.URL
	RootCAPEM []byte
	Timeout   time.Duration
}

// Executor runs playbooks over HTTP through the SafetyGateway.
type Executor struct {
	client  *http.Client
	timeout time.Duration
}

// NewExecutor builds an executor whose transport always uses the gateway.
func NewExecutor(opts Options) (*Executor, error) {
	if opts.ProxyURL == nil {
		return nil, errors.New("replay executor requires a SafetyGateway proxy URL")
	}
	roots := x509.NewCertPool()
	if len(opts.RootCAPEM) > 0 && !roots.AppendCertsFromPEM(opts.RootCAPEM) {
		return nil, errors.New("invalid gateway CA PEM for replay executor")
	}
	timeout := opts.Timeout
	if timeout <= 0 {
		timeout = 10 * time.Second
	}
	transport := &http.Transport{
		Proxy:               http.ProxyURL(opts.ProxyURL),
		TLSClientConfig:     &tls.Config{RootCAs: roots, MinVersion: tls.VersionTLS12},
		ForceAttemptHTTP2:   false,
		MaxIdleConns:        8,
		IdleConnTimeout:     30 * time.Second,
		TLSHandshakeTimeout: 10 * time.Second,
		GetProxyConnectHeader: func(ctx context.Context, _ *url.URL, _ string) (http.Header, error) {
			return gateway.ProxyConnectHeader(ctx), nil
		},
	}
	return &Executor{
		client:  &http.Client{Transport: transport, Timeout: timeout},
		timeout: timeout,
	}, nil
}

// StepResult captures the outcome of one executed step.
type StepResult struct {
	StepID      string
	StatusCode  int
	Passed      bool
	Extracted   map[string]string
	Error       string
	BlockReason string
}

// Result is the three-state verdict plus per-step trace.
type Result struct {
	Verdict string
	Reason  string
	Steps   []StepResult
}

// Run parses YAML playbook text and executes it.
func (e *Executor) Run(ctx context.Context, yamlText string, input Input) (*Result, error) {
	playbook, err := ParsePlaybook([]byte(yamlText))
	if err != nil {
		return nil, err
	}
	return e.Execute(ctx, playbook, input)
}

// Execute runs every step in order and derives the three-state verdict:
//   - STILL_VULNERABLE: all precondition steps pass and all core (last-step)
//     assertions pass.
//   - FIXED: preconditions pass, but the core step gets a valid HTTP response
//     whose assertions fail (e.g. 403/404 or the leaked field is gone).
//   - INCONCLUSIVE: transport error, gateway block, >=500 core response,
//     failed preprocessing/extraction, or a failed precondition step.
func (e *Executor) Execute(ctx context.Context, playbook *Playbook, input Input) (*Result, error) {
	if err := playbook.Validate(); err != nil {
		return nil, err
	}
	vars, err := BuildContext(playbook, input.Target, input.Vault)
	if err != nil {
		return nil, err
	}
	result := &Result{Verdict: VerdictInconclusive, Steps: make([]StepResult, 0, len(playbook.Steps))}
	last := len(playbook.Steps) - 1

	for index := range playbook.Steps {
		step := &playbook.Steps[index]
		stepResult := e.runStep(ctx, step, vars, input)
		result.Steps = append(result.Steps, stepResult)

		if stepResult.BlockReason != "" {
			result.Verdict = VerdictInconclusive
			result.Reason = fmt.Sprintf("step %q blocked by safety gateway: %s", step.ID, stepResult.BlockReason)
			return result, nil
		}
		if stepResult.Error != "" {
			result.Verdict = VerdictInconclusive
			result.Reason = fmt.Sprintf("step %q failed: %s", step.ID, stepResult.Error)
			return result, nil
		}
		if index < last {
			if !stepResult.Passed {
				result.Verdict = VerdictInconclusive
				result.Reason = fmt.Sprintf(
					"precondition step %q assertions failed (HTTP %d)", step.ID, stepResult.StatusCode)
				return result, nil
			}
			continue
		}
		if stepResult.Passed {
			result.Verdict = VerdictStillVulnerable
			result.Reason = fmt.Sprintf(
				"core assertions passed on step %q (HTTP %d)", step.ID, stepResult.StatusCode)
			return result, nil
		}
		if stepResult.StatusCode >= 500 {
			result.Verdict = VerdictInconclusive
			result.Reason = fmt.Sprintf(
				"core step %q returned server error HTTP %d", step.ID, stepResult.StatusCode)
			return result, nil
		}
		result.Verdict = VerdictFixed
		result.Reason = fmt.Sprintf(
			"core assertions failed on HTTP %d; vulnerability appears fixed", stepResult.StatusCode)
		return result, nil
	}
	return result, nil
}

func (e *Executor) runStep(ctx context.Context, step *Step, vars map[string]string, input Input) StepResult {
	result := StepResult{StepID: step.ID, Extracted: map[string]string{}}
	ctx = gateway.WithEngagementID(ctx, input.EngagementID)

	method := strings.ToUpper(strings.TrimSpace(step.Request.Method))
	if method == "" {
		method = http.MethodGet
	}
	targetURL, err := Render(step.Request.URL, vars)
	if err != nil {
		result.Error = err.Error()
		return result
	}
	body, err := Render(step.Request.Body, vars)
	if err != nil {
		result.Error = err.Error()
		return result
	}
	headers := make(http.Header, len(step.Request.Headers))
	for key, rawValue := range step.Request.Headers {
		rendered, renderErr := Render(rawValue, vars)
		if renderErr != nil {
			result.Error = renderErr.Error()
			return result
		}
		headers.Set(key, rendered)
	}

	var bodyReader io.Reader
	if body != "" {
		bodyReader = strings.NewReader(body)
	}
	req, err := http.NewRequestWithContext(ctx, method, targetURL, bodyReader)
	if err != nil {
		result.Error = err.Error()
		return result
	}
	for key, values := range headers {
		for _, value := range values {
			req.Header.Add(key, value)
		}
	}
	if input.EngagementID != "" {
		req.Header.Set("X-Nemesis-Engagement-Id", input.EngagementID)
	}
	if input.CheckpointNodeID != "" {
		req.Header.Set("X-Nemesis-Checkpoint-Id", input.CheckpointNodeID)
	}

	resp, err := e.client.Do(req)
	if err != nil {
		result.Error = err.Error()
		return result
	}
	defer func() { _ = resp.Body.Close() }()
	responseBody, readErr := io.ReadAll(io.LimitReader(resp.Body, maxResponseBodyBytes))
	if readErr != nil {
		result.Error = readErr.Error()
		return result
	}
	result.StatusCode = resp.StatusCode

	if reason := resp.Header.Get("X-Nemesis-Block-Reason"); reason != "" {
		result.BlockReason = reason
		return result
	}

	for _, extract := range step.Extract {
		expr, renderErr := Render(extract.Expr, vars)
		if renderErr != nil {
			result.Error = renderErr.Error()
			return result
		}
		value, ok := EvalJSONPathInBody(responseBody, expr)
		if !ok {
			result.Error = fmt.Sprintf("extract %q (%s) did not match response", extract.Name, expr)
			return result
		}
		text := ValueToString(value)
		vars[extract.Name] = text
		result.Extracted[extract.Name] = text
	}

	passed := true
	for _, assertion := range step.Assert {
		if !evaluateAssertion(assertion, resp.StatusCode, responseBody) {
			passed = false
		}
	}
	result.Passed = passed
	return result
}

func evaluateAssertion(assertion Assertion, status int, body []byte) bool {
	switch assertion.Kind {
	case AssertStatusCode:
		want, ok := toInt(assertion.Value)
		return ok && status == want
	case AssertJSONPathExists:
		expr, ok := assertion.Value.(string)
		if !ok {
			return false
		}
		_, exists := EvalJSONPathInBody(body, expr)
		return exists
	case AssertBodyNotContains:
		needle, ok := assertion.Value.(string)
		if !ok {
			return false
		}
		return !strings.Contains(string(body), needle)
	default:
		return false
	}
}
