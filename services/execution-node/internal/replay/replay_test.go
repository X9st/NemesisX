package replay

import (
	"strings"
	"testing"
)

const sampleYAML = `
version: "1.0"
id: "pb-idor-order-detail"
name: "Order Detail IDOR Verification"
severity: "HIGH"
variables:
  base_url: "{{target.base_url}}"
  victim_order_id: "10086"
steps:
  - id: "login_attacker"
    request:
      method: "POST"
      url: "{{base_url}}/api/v1/auth/login"
      headers:
        Content-Type: "application/json"
      body: '{"email": "{{vault.attacker_email}}", "password": "{{vault.attacker_pass}}"}'
    extract:
      - name: "attacker_token"
        type: "jsonpath"
        expr: "$.data.access_token"
    assert:
      - status_code: 200
  - id: "fetch_victim_order"
    request:
      method: "GET"
      url: "{{base_url}}/api/v1/orders/{{victim_order_id}}"
      headers:
        Authorization: "Bearer {{attacker_token}}"
    assert:
      - status_code: 200
      - jsonpath_exists: "$.data.owner_phone"
      - body_not_contains: "Access Denied"
`

func TestParseSamplePlaybook(t *testing.T) {
	pb, err := ParsePlaybook([]byte(sampleYAML))
	if err != nil {
		t.Fatalf("parse: %v", err)
	}
	if pb.ID != "pb-idor-order-detail" || len(pb.Steps) != 2 {
		t.Fatalf("unexpected playbook: %+v", pb)
	}
	if pb.Steps[0].Request.Method != "POST" || len(pb.Steps[0].Extract) != 1 {
		t.Errorf("step 0 parse mismatch: %+v", pb.Steps[0])
	}
	if len(pb.Steps[1].Assert) != 3 {
		t.Fatalf("step 1 assertions = %d, want 3", len(pb.Steps[1].Assert))
	}
	if pb.Steps[1].Assert[0].Kind != AssertStatusCode {
		t.Errorf("assertion kind = %q", pb.Steps[1].Assert[0].Kind)
	}
	if want, ok := toInt(pb.Steps[1].Assert[0].Value); !ok || want != 200 {
		t.Errorf("status_code value = %v", pb.Steps[1].Assert[0].Value)
	}
	if pb.Steps[1].Assert[2].Value != "Access Denied" {
		t.Errorf("body_not_contains value = %v", pb.Steps[1].Assert[2].Value)
	}
}

func TestParsePlaybookValidationErrors(t *testing.T) {
	cases := map[string]string{
		"no steps":         "version: '1.0'\nid: x\nsteps: []\n",
		"missing url":      "id: x\nsteps:\n  - id: s1\n    request:\n      method: GET\n",
		"unknown assert":   "id: x\nsteps:\n  - id: s1\n    request:\n      url: http://x\n    assert:\n      - magic: true\n",
		"bad status type":  "id: x\nsteps:\n  - id: s1\n    request:\n      url: http://x\n    assert:\n      - status_code: \"200\"\n",
		"bad extract type": "id: x\nsteps:\n  - id: s1\n    request:\n      url: http://x\n    extract:\n      - name: tok\n        type: regex\n        expr: '.*'\n",
		"multi key assert": "id: x\nsteps:\n  - id: s1\n    request:\n      url: http://x\n    assert:\n      - status_code: 200\n        body_not_contains: x\n",
		"missing step id":  "id: x\nsteps:\n  - request:\n      url: http://x\n",
		"bad yaml":         "steps: [unclosed",
	}
	for name, body := range cases {
		if _, err := ParsePlaybook([]byte(body)); err == nil {
			t.Errorf("%s: expected parse/validation error", name)
		}
	}
}

func TestEvalJSONPath(t *testing.T) {
	doc := map[string]any{
		"data": map[string]any{
			"access_token": "tok-123",
			"owner_phone":  "13800000000",
			"items": []any{
				map[string]any{"id": float64(7), "name": "first"},
				map[string]any{"id": float64(8), "name": "second"},
			},
			"empty": nil,
		},
	}
	cases := []struct {
		expr   string
		want   any
		exists bool
	}{
		{"$.data.access_token", "tok-123", true},
		{"$.data.items[0].name", "first", true},
		{"$.data.items[1].id", float64(8), true},
		{"$.data.empty", nil, true},
		{"$.data.missing", nil, false},
		{"$.data.items[5].name", nil, false},
		{"$.data.items[-1]", nil, false},
		{"data.access_token", nil, false},
		{"$.data.items[abc]", nil, false},
		{"$..access_token", nil, false},
	}
	for _, tc := range cases {
		got, ok := EvalJSONPath(doc, tc.expr)
		if ok != tc.exists || (ok && got != tc.want) {
			t.Errorf("EvalJSONPath(%q) = (%v,%v), want (%v,%v)", tc.expr, got, ok, tc.want, tc.exists)
		}
	}
	if _, ok := EvalJSONPathInBody([]byte("not json"), "$.a"); ok {
		t.Error("invalid JSON body must not resolve")
	}
	if got, ok := EvalJSONPathInBody([]byte(`{"a":1}`), "$.a"); !ok || got != float64(1) {
		t.Errorf("EvalJSONPathInBody = (%v,%v)", got, ok)
	}
}

func TestValueToString(t *testing.T) {
	cases := []struct {
		in   any
		want string
	}{
		{"text", "text"},
		{float64(42), "42"},
		{float64(3.5), "3.5"},
		{true, "true"},
		{nil, ""},
		{map[string]any{"a": 1.0}, `{"a":1}`},
	}
	for _, tc := range cases {
		if got := ValueToString(tc.in); got != tc.want {
			t.Errorf("ValueToString(%v) = %q, want %q", tc.in, got, tc.want)
		}
	}
}

func TestRenderAndBuildContext(t *testing.T) {
	pb, err := ParsePlaybook([]byte(sampleYAML))
	if err != nil {
		t.Fatalf("parse: %v", err)
	}
	ctx, err := BuildContext(pb, map[string]string{"base_url": "http://127.0.0.1:9999"}, map[string]string{"attacker_email": "a@example.com"})
	if err != nil {
		t.Fatalf("BuildContext: %v", err)
	}
	if ctx["base_url"] != "http://127.0.0.1:9999" || ctx["victim_order_id"] != "10086" {
		t.Fatalf("unexpected context: %v", ctx)
	}
	rendered, err := Render("{{ base_url }}/api/v1/orders/{{victim_order_id}}", ctx)
	if err != nil {
		t.Fatalf("Render: %v", err)
	}
	if rendered != "http://127.0.0.1:9999/api/v1/orders/10086" {
		t.Errorf("rendered = %q", rendered)
	}
	if _, err := Render("{{ undefined_var }}", ctx); err == nil || !strings.Contains(err.Error(), "undefined_var") {
		t.Errorf("undefined variable must error, got %v", err)
	}

	chain := &Playbook{Variables: map[string]string{
		"a": "{{target.x}}-a",
		"b": "{{a}}-b",
	}}
	ctx2, err := BuildContext(chain, map[string]string{"x": "root"}, nil)
	if err != nil {
		t.Fatalf("chained context: %v", err)
	}
	if ctx2["b"] != "root-a-b" {
		t.Errorf("chained variable = %q, want root-a-b", ctx2["b"])
	}
	broken := &Playbook{Variables: map[string]string{"x": "{{missing}}"}}
	if _, err := BuildContext(broken, nil, nil); err == nil {
		t.Error("undefined variable reference must fail BuildContext")
	}
}

func TestEvaluateAssertion(t *testing.T) {
	body := []byte(`{"data":{"owner_phone":"138"}}`)
	cases := []struct {
		assertion Assertion
		status    int
		want      bool
	}{
		{Assertion{Kind: AssertStatusCode, Value: 200}, 200, true},
		{Assertion{Kind: AssertStatusCode, Value: 201}, 200, false},
		{Assertion{Kind: AssertJSONPathExists, Value: "$.data.owner_phone"}, 200, true},
		{Assertion{Kind: AssertJSONPathExists, Value: "$.data.missing"}, 200, false},
		{Assertion{Kind: AssertBodyNotContains, Value: "Access Denied"}, 200, true},
		{Assertion{Kind: AssertBodyNotContains, Value: "owner_phone"}, 200, false},
		{Assertion{Kind: "unknown", Value: true}, 200, false},
	}
	for _, tc := range cases {
		if got := evaluateAssertion(tc.assertion, tc.status, body); got != tc.want {
			t.Errorf("evaluateAssertion(%+v, %d) = %v, want %v", tc.assertion, tc.status, got, tc.want)
		}
	}
}
