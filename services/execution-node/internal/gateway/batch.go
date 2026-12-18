package gateway

import (
	"sync"
	"time"
)

type telemetryBatcher struct {
	mu       sync.Mutex
	records  []TrafficRecord
	maxBatch int
	interval time.Duration
	sink     func() Sink

	stopCh   chan struct{}
	doneCh   chan struct{}
	stopOnce sync.Once
}

func newTelemetryBatcher(maxBatch int, interval time.Duration, sink func() Sink) *telemetryBatcher {
	if maxBatch < 1 {
		maxBatch = 50
	}
	if interval <= 0 {
		interval = 200 * time.Millisecond
	}
	b := &telemetryBatcher{
		maxBatch: maxBatch,
		interval: interval,
		sink:     sink,
		stopCh:   make(chan struct{}),
		doneCh:   make(chan struct{}),
	}
	go b.loop()
	return b
}

func (b *telemetryBatcher) loop() {
	ticker := time.NewTicker(b.interval)
	defer ticker.Stop()
	for {
		select {
		case <-b.stopCh:
			b.flush()
			close(b.doneCh)
			return
		case <-ticker.C:
			b.flush()
		}
	}
}

func (b *telemetryBatcher) enqueue(record TrafficRecord) {
	b.mu.Lock()
	b.records = append(b.records, record)
	var batch []TrafficRecord
	if len(b.records) >= b.maxBatch {
		batch = b.records
		b.records = nil
	}
	b.mu.Unlock()
	if len(batch) > 0 {
		b.emit(batch)
	}
}

func (b *telemetryBatcher) flush() {
	b.mu.Lock()
	if len(b.records) == 0 {
		b.mu.Unlock()
		return
	}
	batch := b.records
	b.records = nil
	b.mu.Unlock()
	b.emit(batch)
}

func (b *telemetryBatcher) emit(batch []TrafficRecord) {
	if sink := b.sink(); sink != nil {
		sink.OnTraffic(batch)
	}
}

func (b *telemetryBatcher) Close() {
	b.stopOnce.Do(func() {
		close(b.stopCh)
		<-b.doneCh
	})
}
