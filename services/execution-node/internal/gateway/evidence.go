package gateway

import (
	"bytes"
	"compress/gzip"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"net/http"
	"sort"
	"strings"
)

const (
	// EvidenceContentType identifies gzip-compressed raw HTTP exchanges.
	EvidenceContentType = "application/gzip+http"
	evidenceSeparator   = "\r\n\r\n===== RESPONSE =====\r\n"
)

// BuildEvidenceCapsule serialises the raw HTTP exchange, truncates it to
// maxBytes (marking truncation) and gzip-compresses it. The SHA-256 digest is
// computed over the compressed bytes that UploadEvidence will carry.
func BuildEvidenceCapsule(
	engagementID string,
	reqDump []byte,
	respDump []byte,
	maxBytes int64,
) EvidenceCapsule {
	if maxBytes <= 0 {
		maxBytes = 10 * 1024 * 1024
	}
	combined := make([]byte, 0, len(reqDump)+len(evidenceSeparator)+len(respDump))
	combined = append(combined, reqDump...)
	combined = append(combined, evidenceSeparator...)
	combined = append(combined, respDump...)

	truncated := false
	if int64(len(combined)) > maxBytes {
		combined = combined[:maxBytes]
		truncated = true
	}

	var compressed bytes.Buffer
	zw := gzip.NewWriter(&compressed)
	_, _ = zw.Write(combined)
	if truncated {
		_, _ = zw.Write([]byte("\r\n[TRUNCATED]\r\n"))
	}
	_ = zw.Close()
	data := compressed.Bytes()
	digest := sha256.Sum256(data)
	return EvidenceCapsule{
		EngagementID: engagementID,
		EvidenceID:   newID(),
		ContentType:  EvidenceContentType,
		Data:         data,
		SHA256:       hex.EncodeToString(digest[:]),
	}
}

// DumpRequest renders a raw HTTP/1.1 request dump for evidence capture.
func DumpRequest(method, requestURI, host string, headers http.Header, body []byte) []byte {
	var buf bytes.Buffer
	fmt.Fprintf(&buf, "%s %s HTTP/1.1\r\n", method, requestURI)
	if host != "" {
		fmt.Fprintf(&buf, "Host: %s\r\n", host)
	}
	writeHeaders(&buf, headers)
	buf.WriteString("\r\n")
	buf.Write(body)
	return buf.Bytes()
}

// DumpResponse renders a raw HTTP/1.1 response dump for evidence capture.
func DumpResponse(statusCode int, headers http.Header, body []byte) []byte {
	var buf bytes.Buffer
	fmt.Fprintf(&buf, "HTTP/1.1 %d %s\r\n", statusCode, http.StatusText(statusCode))
	writeHeaders(&buf, headers)
	buf.WriteString("\r\n")
	buf.Write(body)
	return buf.Bytes()
}

func writeHeaders(buf *bytes.Buffer, headers http.Header) {
	keys := make([]string, 0, len(headers))
	for key := range headers {
		if strings.EqualFold(key, "Proxy-Authorization") || strings.EqualFold(key, "Proxy-Connection") {
			continue
		}
		keys = append(keys, key)
	}
	sort.Strings(keys)
	for _, key := range keys {
		for _, value := range headers.Values(key) {
			fmt.Fprintf(buf, "%s: %s\r\n", key, value)
		}
	}
}
