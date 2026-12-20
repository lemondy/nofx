package trader

import (
	"math"
	"sort"
	"sync"
)

// fqReserveState tracks the lifecycle of an in-flight order's risk reservation.
// Mirrors AlephTX's ExposureReservationLedger invariant: an order whose outcome
// is uncertain (in-flight, pending cancel, or SubmitUnknown) MUST continue to
// occupy risk budget until authoritative terminal evidence is reconciled.
type fqReserveState int

const (
	fqReserveActive        fqReserveState = 1
	fqReservePendingCancel fqReserveState = 2
	fqReserveUncertain     fqReserveState = 3
)

type fqReservation struct {
	Key      string
	Symbol   string
	Side     string
	Notional float64
	State    fqReserveState
}

// fqExposureLedger is a thread-safe, underflow-proof per-order exposure
// reservation ledger with idempotent release closures (Go equivalent of RAII
// ReleaseGuard).
type fqExposureLedger struct {
	mu           sync.Mutex
	maxBudget    float64
	baseExposure float64
	reservedSum  float64
	reservations map[string]fqReservation
}

func newFQExposureLedger(maxBudget float64) *fqExposureLedger {
	if maxBudget < 0 || math.IsNaN(maxBudget) || math.IsInf(maxBudget, 0) {
		maxBudget = 0
	}
	return &fqExposureLedger{
		maxBudget:    maxBudget,
		reservations: make(map[string]fqReservation),
	}
}

// Reserve atomically reserves `notional` for a risk-increasing order if
// `baseExposure + reservedSum + notional <= maxBudget` (when maxBudget > 0).
// Returns an idempotent release function that can safely be deferred without
// ever double-releasing or underflowing.
func (l *fqExposureLedger) Reserve(key, symbol, side string, notional float64, bypassCap bool) (release func(), ok bool) {
	if l == nil || key == "" || notional <= 0 || math.IsNaN(notional) || math.IsInf(notional, 0) {
		return func() {}, false
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	if _, exists := l.reservations[key]; exists {
		return func() {}, false
	}
	if !bypassCap && l.maxBudget > 0 && l.baseExposure+l.reservedSum+notional > l.maxBudget+1e-9 {
		return func() {}, false
	}
	l.reservations[key] = fqReservation{
		Key:      key,
		Symbol:   symbol,
		Side:     side,
		Notional: notional,
		State:    fqReserveActive,
	}
	l.reservedSum += notional

	var once sync.Once
	release = func() {
		once.Do(func() {
			l.releaseLocked(key)
		})
	}
	return release, true
}

func (l *fqExposureLedger) releaseLocked(key string) {
	l.mu.Lock()
	defer l.mu.Unlock()
	res, exists := l.reservations[key]
	if !exists {
		return
	}
	delete(l.reservations, key)
	l.reservedSum -= res.Notional
	if l.reservedSum < 1e-12 {
		l.reservedSum = 0
	}
}

// MarkPendingCancel transitions an active order to pending-cancel while
// KEEPING its exposure reserved (a working order can still fill on the wire).
func (l *fqExposureLedger) MarkPendingCancel(key string) bool {
	if l == nil {
		return false
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	res, exists := l.reservations[key]
	if !exists {
		return false
	}
	res.State = fqReservePendingCancel
	l.reservations[key] = res
	return true
}

// MarkUncertain transitions an order (e.g. SubmitUnknown timeout) to uncertain
// while KEEPING its exposure reserved until exchange reconciliation resolves it.
func (l *fqExposureLedger) MarkUncertain(key string) bool {
	if l == nil {
		return false
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	res, exists := l.reservations[key]
	if !exists {
		return false
	}
	res.State = fqReserveUncertain
	l.reservations[key] = res
	return true
}

// ReleaseOnReconciled releases a reservation ONLY when authoritative terminal
// evidence has been confirmed by exchange reconciliation.
func (l *fqExposureLedger) ReleaseOnReconciled(key string, confirmedTerminal bool) bool {
	if l == nil || !confirmedTerminal {
		return false
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	res, exists := l.reservations[key]
	if !exists {
		return false
	}
	delete(l.reservations, key)
	l.reservedSum -= res.Notional
	if l.reservedSum < 1e-12 {
		l.reservedSum = 0
	}
	return true
}

func (l *fqExposureLedger) ReservedTotal() float64 {
	if l == nil {
		return 0
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.reservedSum
}

func (l *fqExposureLedger) ActiveCount() int {
	if l == nil {
		return 0
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	return len(l.reservations)
}

func (l *fqExposureLedger) SetMaxBudget(maxBudget float64) {
	if l == nil || maxBudget < 0 || math.IsNaN(maxBudget) || math.IsInf(maxBudget, 0) {
		return
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	l.maxBudget = maxBudget
}

// SetBaseExposure seeds live gross exposure from the latest authoritative
// broker.Account() snapshot.
func (l *fqExposureLedger) SetBaseExposure(exposure float64) {
	if l == nil || exposure < 0 || math.IsNaN(exposure) || math.IsInf(exposure, 0) {
		return
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	l.baseExposure = exposure
}

// AddBaseExposure adds confirmed filled risk-increasing notional to baseExposure.
func (l *fqExposureLedger) AddBaseExposure(delta float64) {
	if l == nil || delta <= 0 || math.IsNaN(delta) || math.IsInf(delta, 0) {
		return
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	l.baseExposure += delta
}

// SubBaseExposure subtracts confirmed filled risk-reducing notional from baseExposure.
func (l *fqExposureLedger) SubBaseExposure(delta float64) {
	if l == nil || delta <= 0 || math.IsNaN(delta) || math.IsInf(delta, 0) {
		return
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	l.baseExposure -= delta
	if l.baseExposure < 1e-12 {
		l.baseExposure = 0
	}
}

func (l *fqExposureLedger) BaseExposure() float64 {
	if l == nil {
		return 0
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.baseExposure
}

// UncertainKeys returns reservation keys currently stuck in fqReserveUncertain
// awaiting authoritative per-order reconciliation.
func (l *fqExposureLedger) UncertainKeys() []string {
	if l == nil {
		return nil
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	var keys []string
	for k, res := range l.reservations {
		if res.State == fqReserveUncertain {
			keys = append(keys, k)
		}
	}
	sort.Strings(keys)
	return keys
}

// ReleaseUncertainOnSnapshot is intentionally a safe no-op: a bare
// broker.Account() snapshot cannot prove whether a SubmitUnknown order is still
// working on the wire. Uncertain reservations MUST stay reserved until
// authoritative per-order reconciliation confirms terminal status via
// ReleaseOnReconciled(key, true).
func (l *fqExposureLedger) ReleaseUncertainOnSnapshot() int {
	return 0
}
