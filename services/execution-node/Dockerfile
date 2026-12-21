# NemesisX Execution Node: static Go binary (Runner Agent + SafetyGateway + Playbook Engine)
ARG GO_IMAGE=golang:1.23-alpine
ARG CERTS_IMAGE=python:3.12-slim-bookworm
ARG ALPINE_IMAGE=alpine:3.22

FROM ${GO_IMAGE} AS builder
ARG GOPROXY=https://goproxy.cn,https://proxy.golang.org,direct
ENV CGO_ENABLED=0 \
    GO111MODULE=on \
    GOPROXY=${GOPROXY} \
    GOSUMDB=sum.golang.org
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . .
ARG TARGETOS=linux
ARG TARGETARCH=amd64
RUN CGO_ENABLED=0 GOOS=${TARGETOS} GOARCH=${TARGETARCH} \
    go build -trimpath -ldflags="-s -w" -o /out/nemesis-node ./cmd/nemesis-node

# Minimal CA bundle source for TLS verification without apk network access.
FROM ${CERTS_IMAGE} AS certs

FROM ${ALPINE_IMAGE} AS runtime
RUN apk add --no-cache docker-cli \
    && addgroup -g 10001 -S nemesisx \
    && adduser -u 10001 -S -G nemesisx -h /var/lib/nemesis-node nemesisx \
    && mkdir -p /var/lib/nemesis-node \
    && chown -R nemesisx:nemesisx /var/lib/nemesis-node
COPY --from=certs /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt
COPY --from=builder /out/nemesis-node /usr/local/bin/nemesis-node
USER 10001:10001
EXPOSE 8080 8081
VOLUME ["/var/lib/nemesis-node"]
ENTRYPOINT ["/usr/local/bin/nemesis-node"]
