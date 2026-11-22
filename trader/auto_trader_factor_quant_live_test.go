package trader

import (
	"fmt"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"nofx/store"
	"nofx/trader/binance"
	"nofx/trader/types"
)

func TestFactorQuantAllowLiveGuardAndBroker(t *testing.T) {
	// Default (AllowLive=false) still refuses binance with paper-only message.
	cfgNoOptIn := AutoTraderConfig{
		ID:             "fq-live-no-optin",
		Name:           "fq",
		Exchange:       "binance",
		InitialBalance: 1000,
		StrategyConfig: fqStrategy("crypto"),
	}
	if err := factorQuantGuard(&cfgNoOptIn); err == nil || !strings.Contains(err.Error(), "模拟盘") {
		t.Fatalf("expected paper-only refusal when allow_live=false, got: %v", err)
	}

	// Crypto + AllowLive=true + binance passes guard.
	liveCrypto := &store.StrategyConfig{
		StrategyType: store.StrategyTypeFactorQuant,
		FactorQuantConfig: &store.FactorQuantConfig{
			Market:    store.FactorQuantMarketCrypto,
			AllowLive: true,
		},
	}
	cfgLive := AutoTraderConfig{
		ID:             "fq-live-binance",
		Name:           "fq-live",
		Exchange:       "binance",
		IsCrossMargin:  true,
		InitialBalance: 1000,
		StrategyConfig: liveCrypto,
	}
	if err := factorQuantGuard(&cfgLive); err != nil {
		t.Fatalf("expected crypto allow_live on binance to pass guard, got: %v", err)
	}

	// Non-binance live exchanges remain refused even with AllowLive=true.
	for _, ex := range []string{"bybit", "okx", "bitget", "hyperliquid", "binance_stocks"} {
		bad := cfgLive
		bad.Exchange = ex
		if err := factorQuantGuard(&bad); err == nil {
			t.Fatalf("expected %q to be rejected even with allow_live=true", ex)
		}
	}

	// US market remains strictly paper-only even if AllowLive=true.
	badUS := cfgLive
	badUS.StrategyConfig = &store.StrategyConfig{
		StrategyType: store.StrategyTypeFactorQuant,
		FactorQuantConfig: &store.FactorQuantConfig{
			Market:    store.FactorQuantMarketUS,
			AllowLive: true,
		},
	}
	if err := factorQuantGuard(&badUS); err == nil {
		t.Fatal("expected US allow_live to be rejected")
	}

	// newFactorQuantBroker requires *binance.FuturesTrader for live binance.
	atWrongExec := &AutoTrader{
		exchange: "binance",
		config:   cfgLive,
		trader:   nil,
	}
	if _, err := atWrongExec.newFactorQuantBroker(); err == nil {
		t.Fatal("expected refusal when live binance trader is not *binance.FuturesTrader")
	}

	// newFactorQuantBroker builds live fqFuturesBroker with configured cross margin.
	atLive := &AutoTrader{
		exchange: "binance",
		config:   cfgLive,
		trader:   &binance.FuturesTrader{},
	}
	broker, err := atLive.newFactorQuantBroker()
	if err != nil {
		t.Fatalf("newFactorQuantBroker live binance: %v", err)
	}
	fb, ok := broker.(*fqFuturesBroker)
	if !ok {
		t.Fatalf("expected *fqFuturesBroker, got %T", broker)
	}
	if !fb.live || !fb.isCrossMargin {
		t.Fatalf("expected live=true isCrossMargin=true, got live=%v isCrossMargin=%v", fb.live, fb.isCrossMargin)
	}
}

type fakeLiveBinanceFutures struct {
	calls           []string
	marginErr       error
	openLongErr     error
	closeLongErr    error
	marginCross     bool
	cachedPositions []map[string]interface{}
	livePositions   []map[string]interface{}
	staleReadsLeft  int // simulate exchange read-after-write lag after invalidation
	openOrders      []types.OpenOrder
	minNotional     map[string]float64
	minQtyErr       map[string]bool
	stopCalls       int
	lastStopPrice   float64
}

func (f *fakeLiveBinanceFutures) GetBalance() (map[string]interface{}, error) {
	return map[string]interface{}{"totalWalletBalance": 500.0, "totalUnrealizedProfit": 0.0}, nil
}

func (f *fakeLiveBinanceFutures) GetPositions() ([]map[string]interface{}, error) {
	if f.cachedPositions != nil {
		return f.cachedPositions, nil
	}
	if f.staleReadsLeft > 0 {
		f.staleReadsLeft--
		return nil, nil
	}
	return f.livePositions, nil
}

func (f *fakeLiveBinanceFutures) InvalidateAccountCache() {
	f.calls = append(f.calls, "InvalidateAccountCache")
	f.cachedPositions = nil
}

func (f *fakeLiveBinanceFutures) SetMarginMode(symbol string, cross bool) error {
	f.calls = append(f.calls, fmt.Sprintf("SetMarginMode:%s:%v", symbol, cross))
	f.marginCross = cross
	return f.marginErr
}

func (f *fakeLiveBinanceFutures) SetLeverage(symbol string, leverage int) error {
	f.calls = append(f.calls, fmt.Sprintf("SetLeverage:%s:%d", symbol, leverage))
	return nil
}

func (f *fakeLiveBinanceFutures) OpenLong(symbol string, quantity float64, leverage int) (map[string]interface{}, error) {
	f.calls = append(f.calls, fmt.Sprintf("OpenLong:%s", symbol))
	if f.openLongErr != nil {
		return nil, f.openLongErr
	}
	f.livePositions = []map[string]interface{}{{
		"symbol":      symbol,
		"side":        "long",
		"positionAmt": quantity,
		"entryPrice":  100.0,
		"markPrice":   100.0,
	}}
	return map[string]interface{}{"orderId": 42}, nil
}

func (f *fakeLiveBinanceFutures) OpenShort(symbol string, quantity float64, leverage int) (map[string]interface{}, error) {
	f.calls = append(f.calls, fmt.Sprintf("OpenShort:%s", symbol))
	f.livePositions = []map[string]interface{}{{
		"symbol":      symbol,
		"side":        "short",
		"positionAmt": -quantity,
		"entryPrice":  100.0,
		"markPrice":   100.0,
	}}
	return map[string]interface{}{"orderId": 43}, nil
}

func (f *fakeLiveBinanceFutures) CloseLong(symbol string, quantity float64) (map[string]interface{}, error) {
	f.calls = append(f.calls, fmt.Sprintf("CloseLong:%s", symbol))
	if f.closeLongErr != nil {
		return nil, f.closeLongErr
	}
	f.livePositions = nil
	return map[string]interface{}{"orderId": 44}, nil
}

func (f *fakeLiveBinanceFutures) CloseShort(symbol string, quantity float64) (map[string]interface{}, error) {
	f.calls = append(f.calls, fmt.Sprintf("CloseShort:%s", symbol))
	f.livePositions = nil
	return map[string]interface{}{"orderId": 45}, nil
}

func (f *fakeLiveBinanceFutures) GetMarketPrice(symbol string) (float64, error) { return 100.0, nil }

func (f *fakeLiveBinanceFutures) SetStopLoss(symbol, positionSide string, quantity, stopPrice float64) error {
	f.calls = append(f.calls, fmt.Sprintf("SetStopLoss:%s:%s:%.2f", symbol, positionSide, stopPrice))
	f.stopCalls++
	f.lastStopPrice = stopPrice
	return nil
}

func (f *fakeLiveBinanceFutures) CancelStopLossOrdersForSide(symbol, positionSide string) error {
	return nil
}

func (f *fakeLiveBinanceFutures) FormatQuantity(symbol string, quantity float64) (string, error) {
	if f.minQtyErr[symbol] {
		return "", fmt.Errorf("MIN_QTY: %s quantity rounds down to 0", symbol)
	}
	return fmt.Sprintf("%.4f", quantity), nil
}

func (f *fakeLiveBinanceFutures) GetMinNotional(symbol string) float64 {
	return f.minNotional[symbol]
}

func (f *fakeLiveBinanceFutures) GetOpenOrders(symbol string) ([]types.OpenOrder, error) {
	return f.openOrders, nil
}

func TestFQLiveBrokerMarginModeCacheInvalidationAndStopDedup(t *testing.T) {
	origDelay := fqPostFillPositionRetryDelay
	fqPostFillPositionRetryDelay = 0
	t.Cleanup(func() { fqPostFillPositionRetryDelay = origDelay })

	// 1. Margin/Hedge mode failure aborts before placing any live order.
	f1 := &fakeLiveBinanceFutures{marginErr: fmt.Errorf("Binance account is not in Hedge Mode")}
	b1 := newFQFuturesBroker(f1, 3, 0.2, 0.2)
	b1.live = true
	b1.isCrossMargin = true
	res1 := b1.Place(fqOrder{Symbol: "ETHUSDT", Kind: fqKindOpen, Side: fqSideLong, Qty: 1, Price: 100})
	if res1.OK || !strings.Contains(res1.Err, "Hedge Mode") {
		t.Fatalf("expected margin/hedge failure to abort open, got: %+v", res1)
	}
	for _, c := range f1.calls {
		if strings.HasPrefix(c, "OpenLong") {
			t.Fatalf("OpenLong called despite SetMarginMode failure: %v", f1.calls)
		}
	}

	// 2. Stale 15s cache before open is invalidated so placeStop sees the new position
	//    and places the protective stop; single read-after-write lag retries cleanly.
	//    Live mode skips redundant SetLeverage because binance.FuturesTrader.OpenLong calls it internally.
	f2 := &fakeLiveBinanceFutures{
		cachedPositions: []map[string]interface{}{}, // stale empty cache before open
		staleReadsLeft:  1,                          // 1st fresh read lags, 2nd sees fill
	}
	b2 := newFQFuturesBroker(f2, 3, 0.2, 0.2)
	b2.live = true
	b2.isCrossMargin = true
	res2 := b2.Place(fqOrder{Symbol: "ETHUSDT", Kind: fqKindOpen, Side: fqSideLong, Qty: 1, Price: 100})
	if !res2.OK || res2.StopErr != "" || res2.StopPrice != 80.0 || f2.stopCalls != 1 {
		t.Fatalf("expected live open + cache invalidation + stop @80, got res=%+v stopCalls=%d calls=%v", res2, f2.stopCalls, f2.calls)
	}
	wantPrefix := []string{"SetMarginMode:ETHUSDT:true", "OpenLong:ETHUSDT", "InvalidateAccountCache"}
	for i, w := range wantPrefix {
		if i >= len(f2.calls) || f2.calls[i] != w {
			t.Fatalf("call[%d]=%q want %q (all calls=%v)", i, f2.calls[i], w, f2.calls)
		}
	}

	// 3. If live position still absent after retry on open, surface loud StopErr.
	f3 := &fakeLiveBinanceFutures{staleReadsLeft: 5}
	b3 := newFQFuturesBroker(f3, 3, 0.2, 0.2)
	b3.live = true
	res3 := b3.Place(fqOrder{Symbol: "SOLUSDT", Kind: fqKindOpen, Side: fqSideLong, Qty: 1, Price: 100})
	if !res3.OK || res3.StopErr == "" || !strings.Contains(res3.StopErr, "未查到持仓") {
		t.Fatalf("expected loud StopErr when live position missing after open, got: %+v", res3)
	}

	// 4. Equivalent or tighter resting ClosePosition STOP_MARKET skips redundant SetStopLoss
	//    (never widens a tighter trailing stop on restart); looser stop >0.2% away triggers replacement.
	f2.openOrders = []types.OpenOrder{{
		OrderID:       "algo-1",
		Symbol:        "ETHUSDT",
		Type:          "STOP_MARKET",
		PositionSide:  "LONG",
		StopPrice:     80.05, // within 0.0625% of 80.0
		ClosePosition: true,
	}}
	beforeStops := f2.stopCalls
	if stops := b2.ensureStops(); len(stops) != 1 || stops[0].Err != "" || f2.stopCalls != beforeStops {
		t.Fatalf("expected unchanged resting stop to skip SetStopLoss, stops=%+v stopCalls=%d->%d", stops, beforeStops, f2.stopCalls)
	}
	f2.openOrders[0].StopPrice = 92.0 // tighter profit-locked stop -> must NOT widen back to 80
	if stops := b2.ensureStops(); len(stops) != 1 || stops[0].Err != "" || f2.stopCalls != beforeStops {
		t.Fatalf("expected tighter resting stop to be preserved (never widened), stops=%+v stopCalls=%d->%d", stops, beforeStops, f2.stopCalls)
	}
	f2.openOrders[0].StopPrice = 75.0 // looser than 80 -> must tighten/replace
	if stops := b2.ensureStops(); len(stops) != 1 || stops[0].Err != "" || f2.stopCalls != beforeStops+1 {
		t.Fatalf("expected looser resting stop to trigger SetStopLoss, stops=%+v stopCalls=%d->%d", stops, beforeStops, f2.stopCalls)
	}

	// 5. FormatQty cleanly skips MIN_QTY and below exchange GetMinNotional.
	f2.minQtyErr = map[string]bool{"DUSTUSDT": true}
	f2.minNotional = map[string]float64{"BTCUSDT": 100.0}
	if q, err := b2.FormatQty("DUSTUSDT", 0.0001, 10); err != nil || q != 0 {
		t.Fatalf("expected MIN_QTY -> (0, nil), got (%v, %v)", q, err)
	}
	if q, err := b2.FormatQty("BTCUSDT", 0.0005, 90000); err != nil || q != 0 { // 45 USDT < 100 USDT floor
		t.Fatalf("expected below MIN_NOTIONAL -> (0, nil), got (%v, %v)", q, err)
	}
	if q, err := b2.FormatQty("BTCUSDT", 0.002, 90000); err != nil || q != 0.002 { // 180 USDT >= 100 USDT floor
		t.Fatalf("expected above MIN_NOTIONAL -> 0.002, got (%v, %v)", q, err)
	}
}

func TestFQLiveFailedIncreaseAndUnknownSubmitRestoreStop(t *testing.T) {
	origDelay := fqPostFillPositionRetryDelay
	fqPostFillPositionRetryDelay = 0
	t.Cleanup(func() { fqPostFillPositionRetryDelay = origDelay })

	// 1. Failed fqKindIncrease on live Binance (after OpenLong cancelled resting stop pre-submit)
	//    must immediately restore protection for the existing position.
	f1 := &fakeLiveBinanceFutures{
		openLongErr: fmt.Errorf("insufficient margin"),
		livePositions: []map[string]interface{}{{
			"symbol": "ETHUSDT", "side": "long", "positionAmt": 1.0, "entryPrice": 100.0, "markPrice": 100.0,
		}},
	}
	b1 := newFQFuturesBroker(f1, 3, 0.2, 0.2)
	b1.live = true
	res1 := b1.Place(fqOrder{Symbol: "ETHUSDT", Kind: fqKindIncrease, Side: fqSideLong, Qty: 0.5, Price: 100})
	if res1.OK || f1.stopCalls != 1 || f1.lastStopPrice != 80.0 {
		t.Fatalf("expected failed live increase to restore stop @80, got res=%+v stopCalls=%d lastStop=%.2f", res1, f1.stopCalls, f1.lastStopPrice)
	}

	// 2. ErrSubmitUnknown on live fqKindOpen (exchange may have filled despite timeout)
	//    must invalidate cache and restore stop if position exists.
	f2 := &fakeLiveBinanceFutures{
		openLongErr: fmt.Errorf("timeout: %w", binance.ErrSubmitUnknown),
		livePositions: []map[string]interface{}{{
			"symbol": "SOLUSDT", "side": "long", "positionAmt": 1.0, "entryPrice": 100.0, "markPrice": 100.0,
		}},
	}
	b2 := newFQFuturesBroker(f2, 3, 0.2, 0.2)
	b2.live = true
	res2 := b2.Place(fqOrder{Symbol: "SOLUSDT", Kind: fqKindOpen, Side: fqSideLong, Qty: 1.0, Price: 100})
	if res2.OK || f2.stopCalls != 1 || f2.lastStopPrice != 80.0 {
		t.Fatalf("expected ErrSubmitUnknown live open to restore stop @80, got res=%+v stopCalls=%d lastStop=%.2f", res2, f2.stopCalls, f2.lastStopPrice)
	}
}

func TestFQLiveInitStopsSkipsUnmanagedAndTickStopsWatchdog(t *testing.T) {
	st, err := store.New(filepath.Join(t.TempDir(), "fq_live.db"))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = st.Close() })

	volOff := false
	f := &fakeLiveBinanceFutures{
		livePositions: []map[string]interface{}{{
			"symbol": "BTCUSDT", "side": "long", "positionAmt": 0.1, "entryPrice": 100.0, "markPrice": 100.0,
		}},
	}
	fb := newFQFuturesBroker(f, 3, 0.2, 0.2)
	fb.live = true
	at := &AutoTrader{
		id:       "fq-live-init-guard",
		name:     "fq-live-init-guard",
		exchange: "binance",
		store:    st,
		config: AutoTraderConfig{
			ID:       "fq-live-init-guard",
			Exchange: "binance",
			StrategyConfig: &store.StrategyConfig{
				StrategyType: store.StrategyTypeFactorQuant,
				FactorQuantConfig: &store.FactorQuantConfig{
					Market:          store.FactorQuantMarketCrypto,
					AllowLive:       true,
					VolAdaptiveStop: &volOff,
				},
			},
		},
	}
	fb.at = at

	// Before first rebalance (LastAsOf == ""), neither InitStops nor TickStops may touch unmanaged positions.
	at.factorQuantInitStops(fb)
	at.factorQuantTickStops(fb)
	if f.stopCalls != 0 {
		t.Fatalf("expected live InitStops/TickStops to leave unmanaged positions untouched, stopCalls=%d", f.stopCalls)
	}

	// After first rebalance claims ownership (LastAsOf != ""), TickStops watchdog repairs missing stops
	// even with vol_adaptive_stop=false.
	if err := st.FactorQuant().SetRebalanced(at.id, "2026-11-22", "run-1", "rule-1", time.Now().UTC()); err != nil {
		t.Fatal(err)
	}
	at.factorQuantTickStops(fb)
	if f.stopCalls != 1 || f.lastStopPrice != 80.0 {
		t.Fatalf("expected live TickStops watchdog to repair missing stop @80, stopCalls=%d lastStop=%.2f", f.stopCalls, f.lastStopPrice)
	}
}

func TestFQLiveRunRebalanceStopFlipGateAndOnFirstOrder(t *testing.T) {
	origDelay := fqPostFillPositionRetryDelay
	fqPostFillPositionRetryDelay = 0
	t.Cleanup(func() { fqPostFillPositionRetryDelay = origDelay })

	// 1. Failed close on a direction flip must skip the opposite-side open on the same symbol.
	fFlip := &fakeLiveBinanceFutures{
		closeLongErr: fmt.Errorf("exchange busy"),
		livePositions: []map[string]interface{}{{
			"symbol": "ETHUSDT", "side": "long", "positionAmt": 1.0, "entryPrice": 100.0, "markPrice": 100.0,
		}},
	}
	bFlip := newFQFuturesBroker(fFlip, 3, 0.2, 0.2)
	bFlip.live = true
	targetsFlip := &quantTargets{AsOf: "2026-11-22", Weights: map[string]float64{"ETHUSDT": -0.5}}
	firstCalls := 0
	repFlip := fqRunRebalance(bFlip, targetsFlip, fqPlanConfig{
		CapitalFraction: 1,
		Band:            0.1,
		MinOrder:        10,
		OnFirstOrder:    func() { firstCalls++ },
	})
	if firstCalls != 1 {
		t.Fatalf("expected OnFirstOrder called once, got %d", firstCalls)
	}
	for _, c := range fFlip.calls {
		if strings.HasPrefix(c, "OpenShort") {
			t.Fatalf("OpenShort should have been gated after failed CloseLong: calls=%v", fFlip.calls)
		}
	}
	if repFlip.failedCount() < 2 {
		t.Fatalf("expected both failed close and skipped open recorded as failed, results=%+v", repFlip.Results)
	}

	// 2. ShouldStop before order #1 cancels cleanly without firing OnFirstOrder or placing orders.
	fStop0 := &fakeLiveBinanceFutures{}
	bStop0 := newFQFuturesBroker(fStop0, 3, 0.2, 0.2)
	bStop0.live = true
	targetsTwo := &quantTargets{AsOf: "2026-11-22", Weights: map[string]float64{"AAAUSDT": 0.4, "BBBUSDT": 0.4}}
	firstCalls0 := 0
	repStop0 := fqRunRebalance(bStop0, targetsTwo, fqPlanConfig{
		CapitalFraction: 1,
		Band:            0.1,
		MinOrder:        10,
		ShouldStop:      func() bool { return true },
		OnFirstOrder:    func() { firstCalls0++ },
	})
	if repStop0.Err == nil || firstCalls0 != 0 || len(repStop0.Results) != 0 {
		t.Fatalf("expected immediate cancel before order #1, got err=%v firstCalls=%d results=%d", repStop0.Err, firstCalls0, len(repStop0.Results))
	}

	// 3. ShouldStop after order #1 marks rep.Aborted=true and stops placing order #2.
	fStop1 := &fakeLiveBinanceFutures{}
	bStop1 := newFQFuturesBroker(fStop1, 3, 0.2, 0.2)
	bStop1.live = true
	checks := 0
	repStop1 := fqRunRebalance(bStop1, targetsTwo, fqPlanConfig{
		CapitalFraction: 1,
		Band:            0.1,
		MinOrder:        10,
		ShouldStop: func() bool {
			checks++
			return checks > 1
		},
	})
	if repStop1.Err != nil || !repStop1.Aborted || len(repStop1.Results) != 1 {
		t.Fatalf("expected mid-rebalance stop to abort after order #1, got err=%v aborted=%v results=%d", repStop1.Err, repStop1.Aborted, len(repStop1.Results))
	}
}

func TestFQLiveDrawdownTrimNoDeadlockOnDust(t *testing.T) {
	// Position is 100 USDT notional; 30% trim is 30 USDT which falls below a 50 USDT minNotional floor.
	// FormatQty returns (0, nil) -> fqApplyDrawdownTrim must mark that leg converged (no infinite deadlock).
	f := &fakeLiveBinanceFutures{
		minNotional: map[string]float64{"BTCUSDT": 50.0},
		livePositions: []map[string]interface{}{{
			"symbol": "BTCUSDT", "side": "long", "positionAmt": 1.0, "entryPrice": 100.0, "markPrice": 100.0,
		}},
	}
	b := newFQFuturesBroker(f, 3, 0.2, 0.2)
	b.live = true
	at := &AutoTrader{
		id:       "fq-dd-dust",
		name:     "fq-dd-dust",
		exchange: "binance",
		config: AutoTraderConfig{
			ID:       "fq-dd-dust",
			Exchange: "binance",
			StrategyConfig: &store.StrategyConfig{
				StrategyType: store.StrategyTypeFactorQuant,
				FactorQuantConfig: &store.FactorQuantConfig{
					Market:    store.FactorQuantMarketCrypto,
					AllowLive: true,
				},
			},
		},
	}
	acct := &fqAccount{
		Equity: 500,
		Positions: []fqPosition{{
			Symbol: "BTCUSDT", Side: fqSideLong, Qty: 1.0, Entry: 100, Mark: 100,
		}},
	}
	state := &store.FactorQuantState{PendingDDScale: 0.7}
	at.fqApplyDrawdownTrim(b, acct, state, 0.7)
	if state.PendingDDScale != 0 || state.AppliedDDScale != 0.7 {
		t.Fatalf("expected dust drawdown trim to complete without deadlocking, got applied=%.2f pending=%.2f targets=%q",
			state.AppliedDDScale, state.PendingDDScale, state.DDTrimTargets)
	}
}

func TestFQLiveBuildRecordLabels(t *testing.T) {
	rep := &fqRebalanceReport{
		Targets: &quantTargets{AsOf: "2026-11-22", RunID: "r1", Rule: quantRule{Name: "rule-1"}},
		Before:  &fqAccount{Equity: 500, Balance: 500},
		After:   &fqAccount{Equity: 500, Balance: 500},
	}
	dec := fqDecision{Horizon: 3, Reason: "test"}
	liveRec := fqBuildRecord(rep, dec, &store.FactorQuantConfig{Market: store.FactorQuantMarketCrypto, AllowLive: true}, 500, time.Now().UTC())
	if !strings.Contains(liveRec.CoTTrace, "实盘 Binance 合约") || strings.Contains(liveRec.CoTTrace, "仅模拟盘") {
		t.Fatalf("unexpected live CoTTrace header: %s", liveRec.CoTTrace)
	}
	paperRec := fqBuildRecord(rep, dec, &store.FactorQuantConfig{Market: store.FactorQuantMarketCrypto, AllowLive: false}, 500, time.Now().UTC())
	if !strings.Contains(paperRec.CoTTrace, "仅模拟盘") {
		t.Fatalf("unexpected paper CoTTrace header: %s", paperRec.CoTTrace)
	}
}
