package replay

import (
	"fmt"
	"regexp"
	"strings"
)

var placeholderRE = regexp.MustCompile(`\{\{\s*([A-Za-z0-9_.\-]+)\s*\}\}`)

// Render substitutes {{ key }} placeholders using ctx. Unknown keys return an
// error so broken playbooks fail closed instead of sending literal templates.
func Render(template string, ctx map[string]string) (string, error) {
	var missing string
	out := placeholderRE.ReplaceAllStringFunc(template, func(match string) string {
		key := strings.TrimSpace(placeholderRE.FindStringSubmatch(match)[1])
		value, ok := ctx[key]
		if !ok {
			if missing == "" {
				missing = key
			}
			return match
		}
		return value
	})
	if missing != "" {
		return "", fmt.Errorf("undefined template variable %q", missing)
	}
	return out, nil
}

// BuildContext builds the template context: target.<k>, vault.<k>, then
// playbook-level variables (rendered in declaration order, each may reference
// target/vault/earlier variables).
func BuildContext(pb *Playbook, target, vault map[string]string) (map[string]string, error) {
	ctx := make(map[string]string, len(target)+len(vault)+len(pb.Variables))
	for k, v := range target {
		ctx["target."+k] = v
	}
	for k, v := range vault {
		ctx["vault."+k] = v
	}
	// Render declared variables; repeat passes to resolve forward references.
	keys := make([]string, 0, len(pb.Variables))
	for key := range pb.Variables {
		keys = append(keys, key)
	}
	// Preserve deterministic order: YAML map order is lost, so sort keys.
	for i := 0; i < len(keys); i++ {
		for j := i + 1; j < len(keys); j++ {
			if keys[j] < keys[i] {
				keys[i], keys[j] = keys[j], keys[i]
			}
		}
	}
	pending := make(map[string]string, len(pb.Variables))
	for _, key := range keys {
		pending[key] = pb.Variables[key]
	}
	for len(pending) > 0 {
		progressed := false
		for _, key := range keys {
			raw, ok := pending[key]
			if !ok {
				continue
			}
			rendered, err := Render(raw, ctx)
			if err != nil {
				continue // maybe depends on a variable not rendered yet
			}
			ctx[key] = rendered
			delete(pending, key)
			progressed = true
		}
		if !progressed {
			for key := range pending {
				return nil, fmt.Errorf("variable %q references undefined variables", key)
			}
		}
	}
	return ctx, nil
}
