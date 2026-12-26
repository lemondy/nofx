package trader

import (
	"context"
	"errors"
	"testing"
	"time"

	"nofx/market"
	"nofx/market/usstock"
	"nofx/store"
)

func TestStockTickApplyFundingThrottleAndBackoff(t *testing.T) {
	oldLookup := stockLookupSymbol
	oldSettlements := stockFundingSettlements
	t.Cleanup(func() {
		stockLookupSymbol = oldLookup
		stockFundingSettlements = oldSettlements
	})

	calls := 0
	var fetchErr error
	stockLookupSymbol = func(context.Context, string) (usstock.SymbolInfo, bool) {
		return usstock.SymbolInfo{Symbol: "COINBUSDT", PerpSymbol: "COINUSDT"}, true
	}
	stockFundingSettlements = func(string, time.Time, time.Time) ([]market.FundingSettlement, error) {
		calls++
		return nil, fetchErr
	}

	at := &AutoTrader{}
	pos := &store.StockPaperPosition{ID: 7, Symbol: "COINBUSDT", Side: store.StockPaperShort, OpenedAt: 1000}
	t0 := time.Date(2026, 12, 26, 10, 0, 0, 0, time.UTC)

	// Initial clean call succeeds and suppresses subsequent ticks for 10m.
	if err := at.stockTickApplyFunding(context.Background(), pos, 200, t0); err != nil {
		t.Fatalf("initial clean call failed: %v", err)
	}
	if calls != 1 {
		t.Fatalf("calls=%d want 1", calls)
	}
	if err := at.stockTickApplyFunding(context.Background(), pos, 200, t0.Add(9*time.Minute)); err != nil {
		t.Fatalf("throttled tick returned err: %v", err)
	}
	if calls != 1 {
		t.Fatalf("expected throttle within 10m, calls=%d", calls)
	}

	// Failure triggers exponential backoff: 2m -> 4m -> 8m -> 15m cap.
	fetchErr = errors.New("status 403")
	tFail := t0.Add(10 * time.Minute)
	waits := []time.Duration{2 * time.Minute, 4 * time.Minute, 8 * time.Minute, 15 * time.Minute, 15 * time.Minute}
	for i, wantWait := range waits {
		wantCalls := i + 2
		if err := at.stockTickApplyFunding(context.Background(), pos, 200, tFail); err == nil {
			t.Fatalf("step %d: expected error", i)
		}
		if calls != wantCalls {
			t.Fatalf("step %d: calls=%d want %d", i, calls, wantCalls)
		}
		if err := at.stockTickApplyFunding(context.Background(), pos, 200, tFail.Add(wantWait-time.Second)); err != nil {
			t.Fatalf("step %d: backoff tick should be suppressed, got %v", i, err)
		}
		if calls != wantCalls {
			t.Fatalf("step %d: backoff violated, calls=%d want %d", i, calls, wantCalls)
		}
		tFail = tFail.Add(wantWait)
	}

	// Recovery resets backoff back to the 10m success poll cadence.
	fetchErr = nil
	if err := at.stockTickApplyFunding(context.Background(), pos, 200, tFail); err != nil {
		t.Fatalf("recovery failed: %v", err)
	}
	recCalls := calls
	if err := at.stockTickApplyFunding(context.Background(), pos, 200, tFail.Add(9*time.Minute)); err != nil {
		t.Fatalf("post-recovery throttle err: %v", err)
	}
	if calls != recCalls {
		t.Fatalf("expected 10m poll after recovery, calls=%d want %d", calls, recCalls)
	}
}
