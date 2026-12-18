package gateway

import (
	"math"
	"sync"
	"time"

	"golang.org/x/time/rate"
)

type breakerKey struct {
	engagementID string
	host         string
}

type windowBucket struct {
	second   int64
	total    int
	failures int
}

type hostBreaker struct {
	limiter     *rate.Limiter
	maxQPS      float64
	threshold   float64
	windowSec   int
	cooldown    time.Duration
	buckets     []windowBucket
	openedUntil time.Time
}

// CircuitBreakers implements per (engagement_id, target_host) token-bucket
// rate limiting and a sliding-window failure-ratio circuit breaker. When a
// breaker opens, Record returns true once so the caller can emit
// TARGET_DEGRADED to the control plane.
type CircuitBreakers struct {
	mu         sync.Mutex
	states     map[breakerKey]*hostBreaker
	now        func() time.Time
	cooldown   time.Duration
	minSamples int
}

// NewCircuitBreakers builds a breaker registry with production defaults.
func NewCircuitBreakers() *CircuitBreakers {
	return &CircuitBreakers{
		states:     make(map[breakerKey]*hostBreaker),
		now:        time.Now,
		cooldown:   10 * time.Second,
		minSamples: 5,
	}
}

func newLimiter(maxQPS float64) *rate.Limiter {
	burst := int(math.Ceil(maxQPS))
	if burst < 1 {
		burst = 1
	}
	return rate.NewLimiter(rate.Limit(maxQPS), burst)
}

// Allow checks whether a request may be forwarded right now.
func (cb *CircuitBreakers) Allow(engagementID, host string, policy SafetyPolicy) (bool, string) {
	cb.mu.Lock()
	defer cb.mu.Unlock()

	key := breakerKey{engagementID: engagementID, host: host}
	state, ok := cb.states[key]
	if !ok {
		state = &hostBreaker{
			limiter:   newLimiter(policy.MaxQPS),
			maxQPS:    policy.MaxQPS,
			threshold: policy.BreakerErrorRateThreshold,
			windowSec: policy.BreakerWindowSeconds,
			cooldown:  cb.cooldown,
		}
		cb.states[key] = state
	} else {
		if state.maxQPS != policy.MaxQPS {
			state.maxQPS = policy.MaxQPS
			state.limiter = newLimiter(policy.MaxQPS)
		}
		state.threshold = policy.BreakerErrorRateThreshold
		state.windowSec = policy.BreakerWindowSeconds
		state.cooldown = cb.cooldown
	}

	now := cb.now()
	if now.Before(state.openedUntil) {
		return false, ReasonCircuitOpen
	}
	if !state.limiter.AllowN(now, 1) {
		return false, ReasonRateLimited
	}
	return true, ""
}

// Record registers the outcome of a forwarded request. failed should be true
// for 502/503/504 responses and network/timeout errors. It returns true on the
// transition that opens the circuit.
func (cb *CircuitBreakers) Record(engagementID, host string, failed bool) bool {
	cb.mu.Lock()
	defer cb.mu.Unlock()

	key := breakerKey{engagementID: engagementID, host: host}
	state, ok := cb.states[key]
	if !ok {
		return false
	}
	now := cb.now()
	sec := now.Unix()
	windowSec := state.windowSec
	if windowSec <= 0 {
		windowSec = 10
	}

	// Drop expired buckets.
	kept := state.buckets[:0]
	for _, b := range state.buckets {
		if sec-b.second < int64(windowSec) {
			kept = append(kept, b)
		}
	}
	state.buckets = kept

	updated := false
	for i := range state.buckets {
		if state.buckets[i].second == sec {
			state.buckets[i].total++
			if failed {
				state.buckets[i].failures++
			}
			updated = true
			break
		}
	}
	if !updated {
		b := windowBucket{second: sec, total: 1}
		if failed {
			b.failures = 1
		}
		state.buckets = append(state.buckets, b)
	}

	total, failures := 0, 0
	for _, b := range state.buckets {
		total += b.total
		failures += b.failures
	}
	threshold := state.threshold
	if threshold <= 0 {
		threshold = 0.3
	}
	if total < cb.minSamples {
		return false
	}
	if float64(failures)/float64(total) <= threshold {
		return false
	}
	if now.Before(state.openedUntil) {
		// Already open: only signal the transition once.
		return false
	}
	state.openedUntil = now.Add(state.cooldown)
	state.buckets = nil
	return true
}

// CircuitOpen reports whether the breaker for (engagementID, host) is open.
func (cb *CircuitBreakers) CircuitOpen(engagementID, host string) bool {
	cb.mu.Lock()
	defer cb.mu.Unlock()
	state, ok := cb.states[breakerKey{engagementID: engagementID, host: host}]
	return ok && cb.now().Before(state.openedUntil)
}
