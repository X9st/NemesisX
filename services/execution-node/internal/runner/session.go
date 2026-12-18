package runner

import (
	"context"
	"errors"
	"fmt"
	"sync"
	"time"

	runnerv1 "github.com/X9st/NemesisX/services/execution-node/gen/runner/v1"
	"github.com/X9st/NemesisX/services/execution-node/internal/gateway"
)

const evidenceChunkSize = 256 * 1024

// Session wraps one EstablishSession bidirectional stream. Events are queued
// through a single sender goroutine because gRPC streams allow only one
// concurrent sender.
type Session struct {
	RunnerID string
	client   runnerv1.RunnerControlServiceClient
	stream   runnerv1.RunnerControlService_EstablishSessionClient

	ctx    context.Context
	cancel context.CancelFunc
	sendCh chan *runnerv1.RunnerEvent
	done   chan struct{}

	errMu   sync.Mutex
	sendErr error
}

func newSession(
	ctx context.Context,
	cancel context.CancelFunc,
	runnerID string,
	client runnerv1.RunnerControlServiceClient,
	stream runnerv1.RunnerControlService_EstablishSessionClient,
) *Session {
	session := &Session{
		RunnerID: runnerID,
		client:   client,
		stream:   stream,
		ctx:      ctx,
		cancel:   cancel,
		sendCh:   make(chan *runnerv1.RunnerEvent, 256),
		done:     make(chan struct{}),
	}
	go session.sendLoop()
	return session
}

func (s *Session) sendLoop() {
	defer close(s.done)
	for {
		select {
		case <-s.ctx.Done():
			return
		case event := <-s.sendCh:
			if event == nil {
				continue
			}
			if err := s.stream.Send(event); err != nil {
				s.errMu.Lock()
				if s.sendErr == nil {
					s.sendErr = err
				}
				s.errMu.Unlock()
				s.cancel()
				return
			}
		}
	}
}

// SendEvent enqueues an event on the control stream.
func (s *Session) SendEvent(event *runnerv1.RunnerEvent) error {
	if event == nil {
		return nil
	}
	if event.GetRunnerId() == "" {
		event.RunnerId = s.RunnerID
	}
	if event.GetTimestampMs() == 0 {
		event.TimestampMs = time.Now().UnixMilli()
	}
	select {
	case s.sendCh <- event:
		return nil
	case <-s.ctx.Done():
		s.errMu.Lock()
		err := s.sendErr
		s.errMu.Unlock()
		if err == nil {
			err = s.ctx.Err()
		}
		return fmt.Errorf("session closed: %w", err)
	}
}

// Context returns the session-scoped context (cancelled on disconnect).
func (s *Session) Context() context.Context { return s.ctx }

// Close terminates the sender loop; safe to call multiple times.
func (s *Session) Close() {
	s.cancel()
	<-s.done
}

// UploadEvidence streams a compressed evidence capsule to the control plane in
// 256 KiB chunks, carrying the SHA-256 checksum on the final chunk.
func (s *Session) UploadEvidence(ctx context.Context, capsule gateway.EvidenceCapsule) (*runnerv1.UploadEvidenceResponse, error) {
	if capsule.EngagementID == "" || capsule.EvidenceID == "" {
		return nil, errors.New("evidence capsule is missing engagement_id or evidence_id")
	}
	uploadCtx, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()

	stream, err := s.client.UploadEvidence(uploadCtx)
	if err != nil {
		return nil, fmt.Errorf("open UploadEvidence stream: %w", err)
	}
	data := capsule.Data
	if len(data) == 0 {
		return nil, errors.New("evidence capsule is empty")
	}
	for offset := 0; offset < len(data); offset += evidenceChunkSize {
		end := offset + evidenceChunkSize
		if end > len(data) {
			end = len(data)
		}
		last := end >= len(data)
		chunk := &runnerv1.EvidenceChunk{
			EngagementId: capsule.EngagementID,
			EvidenceId:   capsule.EvidenceID,
			ContentType:  capsule.ContentType,
			Data:         data[offset:end],
			IsFinal:      last,
		}
		if last {
			chunk.Sha256Checksum = capsule.SHA256
		}
		if err := stream.Send(chunk); err != nil {
			return nil, fmt.Errorf("send evidence chunk: %w", err)
		}
	}
	resp, err := stream.CloseAndRecv()
	if err != nil {
		return nil, fmt.Errorf("UploadEvidence failed: %w", err)
	}
	return resp, nil
}
