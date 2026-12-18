package replay

import (
	"encoding/json"
	"fmt"
	"strconv"
	"strings"
)

// EvalJSONPath evaluates a pragmatic JSONPath subset against decoded JSON:
// root "$", dotted fields ".name" and array indexes "[0]". It returns the
// resolved value and whether the path exists.
func EvalJSONPath(root any, expr string) (any, bool) {
	path := strings.TrimSpace(expr)
	if !strings.HasPrefix(path, "$") {
		return nil, false
	}
	current := root
	i := 1
	for i < len(path) {
		switch path[i] {
		case '.':
			i++
			start := i
			for i < len(path) && path[i] != '.' && path[i] != '[' {
				i++
			}
			field := path[start:i]
			if field == "" {
				return nil, false
			}
			obj, ok := current.(map[string]any)
			if !ok {
				return nil, false
			}
			value, exists := obj[field]
			if !exists {
				return nil, false
			}
			current = value
		case '[':
			end := strings.IndexByte(path[i:], ']')
			if end < 0 {
				return nil, false
			}
			indexPart := strings.TrimSpace(path[i+1 : i+end])
			index, err := strconv.Atoi(indexPart)
			if err != nil {
				return nil, false
			}
			arr, ok := current.([]any)
			if !ok || index < 0 || index >= len(arr) {
				return nil, false
			}
			current = arr[index]
			i += end + 1
		default:
			return nil, false
		}
	}
	return current, true
}

// EvalJSONPathInBody decodes JSON body bytes and evaluates expr.
func EvalJSONPathInBody(body []byte, expr string) (any, bool) {
	var doc any
	if err := json.Unmarshal(body, &doc); err != nil {
		return nil, false
	}
	return EvalJSONPath(doc, expr)
}

// ValueToString renders an extracted JSON value as a template variable string.
func ValueToString(value any) string {
	switch v := value.(type) {
	case string:
		return v
	case nil:
		return ""
	case float64:
		if v == float64(int64(v)) {
			return strconv.FormatInt(int64(v), 10)
		}
		return strconv.FormatFloat(v, 'f', -1, 64)
	case bool:
		return strconv.FormatBool(v)
	default:
		encoded, err := json.Marshal(v)
		if err != nil {
			return fmt.Sprint(v)
		}
		return string(encoded)
	}
}
