ARG ALPINE_IMAGE=alpine:3.22
FROM ${ALPINE_IMAGE}
RUN apk add --no-cache ca-certificates curl bash jq bind-tools python3
WORKDIR /workspace
