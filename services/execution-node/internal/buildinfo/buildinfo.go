// Package buildinfo holds build-time metadata for the nemesis-node binary.
package buildinfo

// Version can be overridden at build time with:
//
//	go build -ldflags "-X github.com/X9st/NemesisX/services/execution-node/internal/buildinfo.Version=1.2.3"
var Version = "0.1.0"
