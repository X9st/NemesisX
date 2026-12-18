// Package replay implements the 0-Token deterministic Playbook engine:
// NemesisX YAML DSL parsing, templating, JSONPath extraction, assertions and
// three-state verdicts (STILL_VULNERABLE / FIXED / INCONCLUSIVE).
package replay

import (
	"fmt"
	"strings"

	"gopkg.in/yaml.v3"
)

// Verdict strings matching the proto/control-plane contract.
const (
	VerdictStillVulnerable = "STILL_VULNERABLE"
	VerdictFixed           = "FIXED"
	VerdictInconclusive    = "INCONCLUSIVE"
)

// Supported assertion kinds.
const (
	AssertStatusCode      = "status_code"
	AssertJSONPathExists  = "jsonpath_exists"
	AssertBodyNotContains = "body_not_contains"
)

// Playbook is a parsed NemesisX YAML playbook.
type Playbook struct {
	Version   string            `yaml:"version"`
	ID        string            `yaml:"id"`
	Name      string            `yaml:"name"`
	Severity  string            `yaml:"severity"`
	Variables map[string]string `yaml:"variables"`
	Steps     []Step            `yaml:"steps"`
}

// Step is one request in the playbook.
type Step struct {
	ID      string        `yaml:"id"`
	Request RequestSpec   `yaml:"request"`
	Extract []ExtractSpec `yaml:"extract"`
	Assert  []Assertion   `yaml:"assert"`
}

// RequestSpec describes the HTTP request of a step.
type RequestSpec struct {
	Method  string            `yaml:"method"`
	URL     string            `yaml:"url"`
	Headers map[string]string `yaml:"headers"`
	Body    string            `yaml:"body"`
}

// ExtractSpec names a value extracted from a step response.
type ExtractSpec struct {
	Name string `yaml:"name"`
	Type string `yaml:"type"`
	Expr string `yaml:"expr"`
}

// Assertion is a single-key YAML mapping such as “status_code: 200“.
type Assertion struct {
	Kind  string
	Value any
}

// UnmarshalYAML decodes a one-key mapping into Kind/Value.
func (a *Assertion) UnmarshalYAML(node *yaml.Node) error {
	if node.Kind != yaml.MappingNode || len(node.Content) != 2 {
		return fmt.Errorf("assertion must be a single-key mapping")
	}
	a.Kind = strings.TrimSpace(node.Content[0].Value)
	var value any
	if err := node.Content[1].Decode(&value); err != nil {
		return fmt.Errorf("assertion %q: %w", a.Kind, err)
	}
	a.Value = value
	return nil
}

// ParsePlaybook parses and validates YAML playbook text.
func ParsePlaybook(data []byte) (*Playbook, error) {
	var pb Playbook
	if err := yaml.Unmarshal(data, &pb); err != nil {
		return nil, fmt.Errorf("parse playbook YAML: %w", err)
	}
	if err := pb.Validate(); err != nil {
		return nil, err
	}
	return &pb, nil
}

// Validate checks the structural contract of a playbook.
func (p *Playbook) Validate() error {
	if len(p.Steps) == 0 {
		return fmt.Errorf("playbook %q has no steps", p.ID)
	}
	for i := range p.Steps {
		step := &p.Steps[i]
		if strings.TrimSpace(step.ID) == "" {
			return fmt.Errorf("step %d: id is required", i)
		}
		if strings.TrimSpace(step.Request.URL) == "" {
			return fmt.Errorf("step %q: request.url is required", step.ID)
		}
		if strings.TrimSpace(step.Request.Method) == "" {
			step.Request.Method = "GET"
		}
		for _, ext := range step.Extract {
			if strings.TrimSpace(ext.Name) == "" {
				return fmt.Errorf("step %q: extract.name is required", step.ID)
			}
			if ext.Type == "" {
				ext.Type = "jsonpath"
			}
			if strings.ToLower(ext.Type) != "jsonpath" {
				return fmt.Errorf("step %q: unsupported extract type %q", step.ID, ext.Type)
			}
			if strings.TrimSpace(ext.Expr) == "" {
				return fmt.Errorf("step %q: extract.expr is required", step.ID)
			}
		}
		for j := range step.Assert {
			def := step.Assert[j]
			switch def.Kind {
			case AssertStatusCode:
				if _, ok := toInt(def.Value); !ok {
					return fmt.Errorf("step %q: status_code assertion expects an integer", step.ID)
				}
			case AssertJSONPathExists, AssertBodyNotContains:
				if _, ok := def.Value.(string); !ok {
					return fmt.Errorf("step %q: %s assertion expects a string", step.ID, def.Kind)
				}
			default:
				return fmt.Errorf("step %q: unsupported assertion %q", step.ID, def.Kind)
			}
		}
	}
	return nil
}

func toInt(value any) (int, bool) {
	switch v := value.(type) {
	case int:
		return v, true
	case int64:
		return int(v), true
	case float64:
		if float64(int(v)) == v {
			return int(v), true
		}
		return 0, false
	default:
		return 0, false
	}
}
