package trader

import (
	"context"
	"fmt"
	"math"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"nofx/market/usstock"
	"nofx/store"
	"nofx/trader/binance"
	"nofx/trader/paper"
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
	cfgUSNoOptIn := cfgNoOptIn
	cfgUSNoOptIn.StrategyConfig = fqStrategy("us")
	if err := factorQuantGuard(&cfgUSNoOptIn); err == nil || !strings.Contains(err.Error(), "allow_live") {
		t.Fatalf("expected US binance without allow_live to be rejected, got: %v", err)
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

	// US market + AllowLive=true + binance passes guard and uses live futures broker.
	liveUS := cfgLive
	liveUS.ID = "fq-live-us-binance"
	liveUS.StrategyConfig = &store.StrategyConfig{
		StrategyType: store.StrategyTypeFactorQuant,
		FactorQuantConfig: &store.FactorQuantConfig{
			Market:    store.FactorQuantMarketUS,
			AllowLive: true,
			Leverage:  3,
		},
	}
	if err := factorQuantGuard(&liveUS); err != nil {
		t.Fatalf("expected US allow_live on binance to pass guard, got: %v", err)
	}
	for _, ex := range []string{"bybit", "okx", "binance_stocks"} {
		badUS := liveUS
		badUS.Exchange = ex
		if err := factorQuantGuard(&badUS); err == nil {
			t.Fatalf("expected US allow_live on %q to be rejected", ex)
		}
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

	// Live US trader uses live *fqFuturesBroker and does NOT route UI reads to US stock_paper ledger.
	atLiveUS := &AutoTrader{
		exchange: "binance",
		config:   liveUS,
		trader:   &binance.FuturesTrader{},
	}
	if atLiveUS.isFactorQuantUS() {
		t.Fatal("expected live US binance trader to have isFactorQuantUS() == false (uses futures reader, not stock_paper ledger)")
	}
	usBroker, err := atLiveUS.newFactorQuantBroker()
	if err != nil {
		t.Fatalf("newFactorQuantBroker live US binance: %v", err)
	}
	usFB, ok := usBroker.(*fqFuturesBroker)
	if !ok || !usFB.live || !usFB.isCrossMargin || usFB.leverage != 3 {
		t.Fatalf("unexpected live US broker: %T %+v", usBroker, usFB)
	}
	st, err := store.New(filepath.Join(t.TempDir(), "fq_us_live.db"))
	if err != nil {
		t.Fatal(err)
	}
	defer st.Close()
	if err := factorQuantInitLedger(&liveUS, st); err != nil {
		t.Fatalf("factorQuantInitLedger live US: %v", err)
	}
	if acct, err := st.StockPaper().GetAccount(liveUS.ID); err != nil || acct != nil {
		t.Fatalf("expected no stock_paper ledger created for live US trader, got acct=%+v err=%v", acct, err)
	}
}

type fakeLiveBinanceFutures struct {
	calls           []string
	marginErr       error
	openLongErr     error
	closeLongErr    error
	balanceErr      error
	equity          float64
	prices          map[string]float64
	multiPos        bool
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
	if f.balanceErr != nil {
		return nil, f.balanceErr
	}
	eq := 500.0
	if f.equity > 0 {
		eq = f.equity
	}
	return map[string]interface{}{"totalWalletBalance": eq, "totalUnrealizedProfit": 0.0}, nil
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

func (f *fakeLiveBinanceFutures) priceOf(symbol string) float64 {
	if p := f.prices[symbol]; p > 0 {
		return p
	}
	return 100.0
}

func (f *fakeLiveBinanceFutures) upsertPos(symbol, side string, signedAmt float64) {
	px := f.priceOf(symbol)
	if !f.multiPos {
		f.livePositions = []map[string]interface{}{{
			"symbol": symbol, "side": side, "positionAmt": signedAmt, "entryPrice": px, "markPrice": px,
		}}
		return
	}
	for _, p := range f.livePositions {
		if p["symbol"] == symbol && p["side"] == side {
			p["positionAmt"] = p["positionAmt"].(float64) + signedAmt
			return
		}
	}
	f.livePositions = append(f.livePositions, map[string]interface{}{
		"symbol": symbol, "side": side, "positionAmt": signedAmt, "entryPrice": px, "markPrice": px,
	})
}

func (f *fakeLiveBinanceFutures) removePos(symbol, side string) {
	if !f.multiPos {
		f.livePositions = nil
		return
	}
	var kept []map[string]interface{}
	for _, p := range f.livePositions {
		if p["symbol"] == symbol && p["side"] == side {
			continue
		}
		kept = append(kept, p)
	}
	f.livePositions = kept
}

func (f *fakeLiveBinanceFutures) OpenLong(symbol string, quantity float64, leverage int) (map[string]interface{}, error) {
	f.calls = append(f.calls, fmt.Sprintf("OpenLong:%s", symbol))
	if f.openLongErr != nil {
		return nil, f.openLongErr
	}
	f.upsertPos(symbol, "long", quantity)
	return map[string]interface{}{"orderId": 42}, nil
}

func (f *fakeLiveBinanceFutures) OpenShort(symbol string, quantity float64, leverage int) (map[string]interface{}, error) {
	f.calls = append(f.calls, fmt.Sprintf("OpenShort:%s", symbol))
	f.upsertPos(symbol, "short", -quantity)
	return map[string]interface{}{"orderId": 43}, nil
}

func (f *fakeLiveBinanceFutures) CloseLong(symbol string, quantity float64) (map[string]interface{}, error) {
	f.calls = append(f.calls, fmt.Sprintf("CloseLong:%s", symbol))
	if f.closeLongErr != nil {
		return nil, f.closeLongErr
	}
	f.removePos(symbol, "long")
	return map[string]interface{}{"orderId": 44}, nil
}

func (f *fakeLiveBinanceFutures) CloseShort(symbol string, quantity float64) (map[string]interface{}, error) {
	f.calls = append(f.calls, fmt.Sprintf("CloseShort:%s", symbol))
	f.removePos(symbol, "short")
	return map[string]interface{}{"orderId": 45}, nil
}

func (f *fakeLiveBinanceFutures) GetMarketPrice(symbol string) (float64, error) {
	return f.priceOf(symbol), nil
}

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
	if stops := b2.ensureStops(); len(stops) != 1 || stops[0].Err != "" || !stops[0].Kept || f2.stopCalls != beforeStops {
		t.Fatalf("expected unchanged resting stop to skip SetStopLoss with Kept=true, stops=%+v stopCalls=%d->%d", stops, beforeStops, f2.stopCalls)
	}
	f2.openOrders[0].StopPrice = 92.0 // tighter profit-locked stop -> must NOT widen back to 80
	if stops := b2.ensureStops(); len(stops) != 1 || stops[0].Err != "" || !stops[0].Kept || f2.stopCalls != beforeStops {
		t.Fatalf("expected tighter resting stop to be preserved (Kept=true, never widened), stops=%+v stopCalls=%d->%d", stops, beforeStops, f2.stopCalls)
	}
	f2.openOrders[0].StopPrice = 75.0 // looser than 80 -> must tighten/replace
	if stops := b2.ensureStops(); len(stops) != 1 || stops[0].Err != "" || stops[0].Kept || f2.stopCalls != beforeStops+1 {
		t.Fatalf("expected looser resting stop to trigger SetStopLoss with Kept=false, stops=%+v stopCalls=%d->%d", stops, beforeStops, f2.stopCalls)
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
	usLiveCfg := &store.FactorQuantConfig{Market: store.FactorQuantMarketUS, AllowLive: true, Leverage: 3}
	usLiveRec := fqBuildRecord(rep, dec, usLiveCfg, 500, time.Now().UTC())
	if !strings.Contains(usLiveRec.CoTTrace, "美股 实盘 Binance 永续合约账户") || !strings.Contains(usLiveRec.CoTTrace, "实盘 Binance 美股永续合约") || strings.Contains(usLiveRec.CoTTrace, "仅模拟盘") {
		t.Fatalf("unexpected US live CoTTrace header: %s", usLiveRec.CoTTrace)
	}
	if fqLeverageOf(usLiveCfg) != 3 {
		t.Fatalf("expected US live leverage 3, got %d", fqLeverageOf(usLiveCfg))
	}
	if fqUSCostRate(usLiveCfg) != 0 {
		t.Fatalf("expected US live paper cost rate 0, got %v", fqUSCostRate(usLiveCfg))
	}
	paperRec := fqBuildRecord(rep, dec, &store.FactorQuantConfig{Market: store.FactorQuantMarketCrypto, AllowLive: false}, 500, time.Now().UTC())
	if !strings.Contains(paperRec.CoTTrace, "仅模拟盘") {
		t.Fatalf("unexpected paper CoTTrace header: %s", paperRec.CoTTrace)
	}
}

func TestFQUSLivePerpSymbolMappingAndFailClosed(t *testing.T) {
	lookup := func(_ context.Context, sym string) (usstock.SymbolInfo, bool) {
		switch sym {
		case "AMDBUSDT":
			return usstock.SymbolInfo{Symbol: "AMDBUSDT", PerpSymbol: "AMDUSDT", Underlying: "AMD"}, true
		case "ALABBUSDT":
			return usstock.SymbolInfo{Symbol: "ALABBUSDT", PerpSymbol: "ALABUSDT", Underlying: "ALAB"}, true
		case "NFLXBUSDT":
			return usstock.SymbolInfo{Symbol: "NFLXBUSDT", PerpSymbol: "NFLXUSDT", Underlying: "NFLX"}, true
		default:
			return usstock.SymbolInfo{}, false
		}
	}

	src := &quantTargets{
		Version: quantTargetsVersion,
		Market:  store.FactorQuantMarketUS,
		Status:  quantStatusOK,
		AsOf:    "2026-11-20",
		Horizon: 20,
		Weights: map[string]float64{
			"AMDBUSDT":     0.10,
			"ALABBUSDT":    0.05,
			"NFLXBUSDT":    -0.08,
			"DELISTDBUSDT": -0.04,
		},
		Pct: map[string]float64{
			"AMDBUSDT":  0.95,
			"ALABBUSDT": 0.85,
			"NFLXBUSDT": 0.10,
		},
		Excluded: map[string]string{
			"AMDBUSDT": "test",
		},
	}

	mapped, warnings, err := fqMapUSLivePerpTargets(src, lookup)
	if err != nil {
		t.Fatalf("unexpected mapping error: %v", err)
	}
	if mapped.Weights["AMDUSDT"] != 0.10 || mapped.Weights["ALABUSDT"] != 0.05 || mapped.Weights["NFLXUSDT"] != -0.08 {
		t.Fatalf("unexpected mapped weights: %+v", mapped.Weights)
	}
	if len(mapped.Weights) != 3 {
		t.Fatalf("expected 3 mapped weights (unmapped skipped), got %d: %+v", len(mapped.Weights), mapped.Weights)
	}
	if mapped.Pct["AMDUSDT"] != 0.95 || mapped.Pct["ALABUSDT"] != 0.85 || mapped.Pct["NFLXUSDT"] != 0.10 {
		t.Fatalf("unexpected mapped pct: %+v", mapped.Pct)
	}
	if mapped.Excluded["AMDUSDT"] != "test" {
		t.Fatalf("unexpected mapped excluded: %+v", mapped.Excluded)
	}
	if len(warnings) != 1 || !strings.Contains(warnings[0], "DELISTDBUSDT") {
		t.Fatalf("expected unmapped warning for DELISTDBUSDT, got: %v", warnings)
	}

	// Already-mapped perp symbols (including tickers ending in 'B' like ALABUSDT) pass through cleanly.
	alreadyMapped := &quantTargets{
		Weights: map[string]float64{"ALABUSDT": 0.05},
	}
	mapped2, warnings2, err := fqMapUSLivePerpTargets(alreadyMapped, lookup)
	if err != nil || len(warnings2) != 0 || mapped2.Weights["ALABUSDT"] != 0.05 {
		t.Fatalf("already-mapped perp symbol failed: mapped=%+v warnings=%v err=%v", mapped2, warnings2, err)
	}

	// Fail-closed: if source has non-zero weights and lookup fails for all of them, MUST return error (never empty Weights).
	brokenLookup := func(context.Context, string) (usstock.SymbolInfo, bool) {
		return usstock.SymbolInfo{}, false
	}
	if _, _, err := fqMapUSLivePerpTargets(src, brokenLookup); err == nil {
		t.Fatal("expected fail-closed error when 0 symbols can be mapped")
	}

	// Empty weights (e.g. status=no_factors) should not error even when lookup fails.
	empty := &quantTargets{Status: "no_factors", Weights: map[string]float64{}}
	if got, _, err := fqMapUSLivePerpTargets(empty, brokenLookup); err != nil || got == nil {
		t.Fatalf("expected empty targets to pass without mapping error, got=%+v err=%v", got, err)
	}
}

func TestFQUSLiveWeekdayRebalanceGate(t *testing.T) {
	asOf := time.Date(2026, 11, 20, 0, 0, 0, 0, time.UTC) // Friday
	targets := &quantTargets{
		Version:  quantTargetsVersion,
		Market:   store.FactorQuantMarketUS,
		Status:   quantStatusOK,
		AsOf:     "2026-11-20",
		asOfDate: asOf,
		Horizon:  20,
		Weights:  map[string]float64{"AMDUSDT": 0.1, "NFLXUSDT": -0.1},
	}
	usLive := &store.FactorQuantConfig{
		Market:    store.FactorQuantMarketUS,
		AllowLive: true,
		Horizon:   0,
		// Keep us_short_mode empty to verify US live allows shorts without paper short switch.
	}

	// 1. Default 5x23 schedule:
	// Blocked: Saturday, Sunday < 21:00 ET, Sun 21:00–21:14 ET open buffer,
	// Mon 09:30–09:44 ET regular open buffer, Mon 15:45–15:59 ET regular close buffer,
	// Mon 19:45–20:59 ET pre-break buffer + daily 20:00–21:00 ET break, Mon 21:00–21:14 ET post-break buffer,
	// Wed before Thanksgiving 21:30 ET (Thu is holiday), Thanksgiving Thu 10:00 ET,
	// Fri half-day 12:45–12:59 ET close buffer, Fri 19:45–23:59 ET (week close buffer & weekend closure).
	blocked5x23 := []time.Time{
		time.Date(2026, 11, 21, 15, 0, 0, 0, time.UTC),  // Sat 10:00 EST
		time.Date(2026, 11, 22, 15, 0, 0, 0, time.UTC),  // Sun 10:00 EST
		time.Date(2026, 11, 23, 1, 59, 0, 0, time.UTC),  // Sun 20:59 EST (1m before week open)
		time.Date(2026, 11, 23, 2, 0, 0, 0, time.UTC),   // Sun 21:00 EST (week open buffer)
		time.Date(2026, 11, 23, 2, 14, 0, 0, time.UTC),  // Sun 21:14 EST (1m before buffer ends)
		time.Date(2026, 11, 23, 14, 30, 0, 0, time.UTC), // Mon 09:30 EST (regular open buffer)
		time.Date(2026, 11, 23, 14, 44, 0, 0, time.UTC), // Mon 09:44 EST
		time.Date(2026, 11, 23, 20, 45, 0, 0, time.UTC), // Mon 15:45 EST (regular close buffer)
		time.Date(2026, 11, 23, 20, 59, 0, 0, time.UTC), // Mon 15:59 EST
		time.Date(2026, 11, 24, 0, 45, 0, 0, time.UTC),  // Mon 19:45 EST (pre-break buffer)
		time.Date(2026, 11, 24, 1, 0, 0, 0, time.UTC),   // Mon 20:00 EST (daily closed break)
		time.Date(2026, 11, 24, 1, 59, 0, 0, time.UTC),  // Mon 20:59 EST
		time.Date(2026, 11, 24, 2, 0, 0, 0, time.UTC),   // Mon 21:00 EST (post-break open buffer)
		time.Date(2026, 11, 24, 2, 14, 0, 0, time.UTC),  // Mon 21:14 EST
		time.Date(2026, 11, 26, 2, 30, 0, 0, time.UTC),  // Wed 21:30 EST (before Thanksgiving holiday)
		time.Date(2026, 11, 26, 15, 0, 0, 0, time.UTC),  // Thu Thanksgiving 10:00 EST
		time.Date(2026, 11, 27, 17, 45, 0, 0, time.UTC), // Fri half-day 12:45 EST (close buffer)
		time.Date(2026, 11, 27, 17, 59, 0, 0, time.UTC), // Fri half-day 12:59 EST
		time.Date(2026, 11, 28, 0, 45, 0, 0, time.UTC),  // Fri 19:45 EST (week close buffer)
		time.Date(2026, 11, 28, 1, 0, 0, 0, time.UTC),   // Fri 20:00 EST (weekend closure)
		time.Date(2026, 11, 28, 2, 30, 0, 0, time.UTC),  // Fri 21:30 EST (weekend closure)
	}
	for _, ts := range blocked5x23 {
		// Use a fresh asOf on that week so max_stale_days doesn't trigger on Thu/Fri cases.
		tCopy := *targets
		tCopy.asOfDate = time.Date(ts.Year(), ts.Month(), ts.Day(), 0, 0, 0, 0, time.UTC)
		tCopy.AsOf = tCopy.asOfDate.Format(factorDateFmt)
		if dec := fqShouldRebalance(&tCopy, usLive, "", false, ts); dec.Rebalance || dec.Code != fqCodeWeekend {
			t.Fatalf("expected first US live 5x23 rebalance on %s to block with weekend, got %+v", ts.Format(time.RFC3339), dec)
		}
		if dec := fqShouldRebalance(&tCopy, usLive, "2026-10-20", true, ts); dec.Rebalance || dec.Code != fqCodeWeekend {
			t.Fatalf("expected periodic US live 5x23 rebalance on %s to block with weekend, got %+v", ts.Format(time.RFC3339), dec)
		}
	}

	// Allowed in 5x23: Sun 21:15 EST, Mon 00:00/04:00/09:29/09:45/15:44/16:00/19:44/21:15 EST,
	// Thanksgiving Thu 21:15 EST (into Black Friday), Fri half-day 12:44 & 13:00 EST.
	allowed5x23 := []time.Time{
		time.Date(2026, 11, 23, 2, 15, 0, 0, time.UTC),  // Sun 21:15 EST (week open after buffer)
		time.Date(2026, 11, 23, 5, 0, 0, 0, time.UTC),   // Mon 00:00 EST (overnight)
		time.Date(2026, 11, 23, 9, 0, 0, 0, time.UTC),   // Mon 04:00 EST (pre-market)
		time.Date(2026, 11, 23, 14, 29, 0, 0, time.UTC), // Mon 09:29 EST (pre-market end)
		time.Date(2026, 11, 23, 14, 45, 0, 0, time.UTC), // Mon 09:45 EST (regular open after buffer)
		time.Date(2026, 11, 23, 15, 0, 0, 0, time.UTC),  // Mon 10:00 EST
		time.Date(2026, 11, 23, 20, 44, 0, 0, time.UTC), // Mon 15:44 EST (before regular close buffer)
		time.Date(2026, 11, 23, 21, 0, 0, 0, time.UTC),  // Mon 16:00 EST (after-hours)
		time.Date(2026, 11, 24, 0, 44, 0, 0, time.UTC),  // Mon 19:44 EST (before daily break buffer)
		time.Date(2026, 11, 24, 2, 15, 0, 0, time.UTC),  // Mon 21:15 EST (after break buffer)
		time.Date(2026, 11, 27, 2, 15, 0, 0, time.UTC),  // Thu 21:15 EST (overnight into Black Friday)
		time.Date(2026, 11, 27, 17, 44, 0, 0, time.UTC), // Fri half-day 12:44 EST
		time.Date(2026, 11, 27, 18, 0, 0, 0, time.UTC),  // Fri half-day 13:00 EST (after-hours)
	}
	for _, ts := range allowed5x23 {
		tCopy := *targets
		tCopy.asOfDate = time.Date(ts.Year(), ts.Month(), ts.Day(), 0, 0, 0, 0, time.UTC)
		tCopy.AsOf = tCopy.asOfDate.Format(factorDateFmt)
		if dec := fqShouldRebalance(&tCopy, usLive, "", false, ts); !dec.Rebalance || dec.Code != fqCodeRebalance {
			t.Fatalf("expected first US live 5x23 rebalance on %s to pass, got %+v", ts.Format(time.RFC3339), dec)
		}
		if dec := fqShouldRebalance(&tCopy, usLive, "2026-10-20", true, ts); !dec.Rebalance || dec.Code != fqCodeRebalance {
			t.Fatalf("expected periodic US live 5x23 rebalance on %s to pass, got %+v", ts.Format(time.RFC3339), dec)
		}
	}

	// 2. Explicit rth_only schedule preserves legacy 09:45–15:45 ET gating (and half-day 09:45–12:45 ET).
	usRTH := &store.FactorQuantConfig{
		Market:              store.FactorQuantMarketUS,
		AllowLive:           true,
		USRebalanceSchedule: store.FactorQuantUSScheduleRTHOnly,
	}
	for _, ts := range []time.Time{
		time.Date(2026, 11, 23, 9, 0, 0, 0, time.UTC),  // Mon 04:00 EST pre-market
		time.Date(2026, 11, 23, 21, 0, 0, 0, time.UTC), // Mon 16:00 EST after-hours
		time.Date(2026, 11, 27, 18, 0, 0, 0, time.UTC), // Fri half-day 13:00 EST
	} {
		tCopy := *targets
		tCopy.asOfDate = time.Date(ts.Year(), ts.Month(), ts.Day(), 0, 0, 0, 0, time.UTC)
		tCopy.AsOf = tCopy.asOfDate.Format(factorDateFmt)
		if dec := fqShouldRebalance(&tCopy, usRTH, "", false, ts); dec.Rebalance || dec.Code != fqCodeWeekend {
			t.Fatalf("expected rth_only on %s to block, got %+v", ts.Format(time.RFC3339), dec)
		}
	}
	mon10 := time.Date(2026, 11, 23, 15, 0, 0, 0, time.UTC)
	monCopy := *targets
	monCopy.asOfDate = time.Date(mon10.Year(), mon10.Month(), mon10.Day(), 0, 0, 0, 0, time.UTC)
	monCopy.AsOf = monCopy.asOfDate.Format(factorDateFmt)
	if dec := fqShouldRebalance(&monCopy, usRTH, "", false, mon10); !dec.Rebalance {
		t.Fatalf("expected rth_only on Mon 10:00 EST to pass, got %+v", dec)
	}

	// Case-insensitive / whitespace-padded "RTH_ONLY" / " rth_only " works identically for both live and paper,
	// and fqUSWindowBlocked enforces the same guard for retry, rolling, and flatten callers.
	for _, rawSched := range []string{"RTH_ONLY", " rth_only "} {
		for _, allowLive := range []bool{true, false} {
			cfg := &store.FactorQuantConfig{
				Market:              store.FactorQuantMarketUS,
				AllowLive:           allowLive,
				USShortMode:         "paper",
				USRebalanceSchedule: rawSched,
			}
			pre := time.Date(2026, 11, 23, 9, 0, 0, 0, time.UTC) // Mon 04:00 EST
			tCopy := *targets
			tCopy.asOfDate = time.Date(pre.Year(), pre.Month(), pre.Day(), 0, 0, 0, 0, time.UTC)
			tCopy.AsOf = tCopy.asOfDate.Format(factorDateFmt)
			if dec := fqShouldRebalance(&tCopy, cfg, "", false, pre); dec.Rebalance || dec.Code != fqCodeWeekend {
				t.Fatalf("sched=%q live=%v pre-market expected weekend block, got %+v", rawSched, allowLive, dec)
			}
			if !fqUSWindowBlocked(cfg, pre) {
				t.Fatalf("sched=%q live=%v pre-market expected fqUSWindowBlocked=true", rawSched, allowLive)
			}
			if fqUSWindowBlocked(cfg, mon10) {
				t.Fatalf("sched=%q live=%v Mon 10:00 EST expected fqUSWindowBlocked=false", rawSched, allowLive)
			}
			at := &AutoTrader{
				id:     "fq-rth-guard",
				name:   "fq-rth-guard",
				config: AutoTraderConfig{StrategyConfig: &store.StrategyConfig{StrategyType: store.StrategyTypeFactorQuant, FactorQuantConfig: cfg}},
			}
			if at.factorQuantFlattenCheck(nil, &tCopy, &store.FactorQuantState{LastAsOf: "2026-10-01"}, pre) {
				t.Fatalf("sched=%q live=%v flatten check must block outside RTH", rawSched, allowLive)
			}
			rollTargets := tCopy
			rollTargets.AsOf = "2026-11-23"
			rollTargets.Pct = map[string]float64{"AMDUSDT": 0.9}
			if at.factorQuantRollingCheck(nil, &rollTargets, &store.FactorQuantState{LastAsOf: "2026-11-20"}, fqDecision{Horizon: 20}, fqRegimeInfo{}, pre) {
				t.Fatalf("sched=%q live=%v rolling check must block outside RTH", rawSched, allowLive)
			}
		}
	}

	// US paper (AllowLive=false) and Crypto live are NOT blocked by the US live session guard.
	sun := time.Date(2026, 11, 22, 15, 0, 0, 0, time.UTC) // Sun 10:00 EST
	usPaper := &store.FactorQuantConfig{Market: store.FactorQuantMarketUS, AllowLive: false, USShortMode: "paper"}
	if dec := fqShouldRebalance(targets, usPaper, "", false, sun); !dec.Rebalance {
		t.Fatalf("expected US paper rebalance on Sunday not to be weekend-gated, got %+v", dec)
	}
	cryptoLive := &store.FactorQuantConfig{Market: store.FactorQuantMarketCrypto, AllowLive: true, Horizon: 3}
	cryptoTargets := &quantTargets{
		Version: quantTargetsVersion, Market: store.FactorQuantMarketCrypto, Status: quantStatusOK,
		AsOf: "2026-11-22", asOfDate: time.Date(2026, 11, 22, 0, 0, 0, 0, time.UTC), Horizon: 3,
		Weights: map[string]float64{"BTCUSDT": 0.5, "ETHUSDT": -0.5},
	}
	if dec := fqShouldRebalance(cryptoTargets, cryptoLive, "", false, sun); !dec.Rebalance {
		t.Fatalf("expected crypto live rebalance on Sunday not to be weekend-gated, got %+v", dec)
	}
}

func TestFQSmallAccountRedistributesUntradableLongs(t *testing.T) {
	// 1. $500 equity, bear tilt (+40% across 8 longs including BTCUSDT $100 floor & ETHUSDT $20 floor,
	//    -60% across 10 small-cap shorts), MinOrder=6, MaxNameWeight=0.10.
	//    BTCUSDT fails even at 0.10 * 500 = $50 (<$100), so its weight redistributes across the
	//    remaining 7 longs — lifting ETHUSDT from $18 (0.036*500) above its $20 minNotional so it opens!
	f := &fakeLiveBinanceFutures{
		equity:   500,
		multiPos: true,
		prices: map[string]float64{
			"BTCUSDT": 60000, "ETHUSDT": 2000, "SOLUSDT": 100, "BNBUSDT": 500,
			"XRPUSDT": 1, "PAXGUSDT": 3000, "DOGEUSDT": 0.1, "HBARUSDT": 0.1,
			"S1USDT": 1, "S2USDT": 1, "S3USDT": 1, "S4USDT": 1, "S5USDT": 1,
			"S6USDT": 1, "S7USDT": 1, "S8USDT": 1, "S9USDT": 1, "S10USDT": 1,
		},
		minNotional: map[string]float64{
			"BTCUSDT": 100,
			"ETHUSDT": 20,
		},
	}
	b := newFQFuturesBroker(f, 3, 0.2, 0.2)
	b.live = true
	tg := &quantTargets{
		AsOf:    "2026-11-26",
		Horizon: 3,
		Rule:    quantRule{Name: "ls_invvol_protected_v1", MaxNameWeight: 0.10},
		Weights: map[string]float64{
			"BTCUSDT": 0.080, "ETHUSDT": 0.036, "SOLUSDT": 0.045, "BNBUSDT": 0.048,
			"XRPUSDT": 0.048, "PAXGUSDT": 0.065, "DOGEUSDT": 0.039, "HBARUSDT": 0.039,
			"S1USDT": -0.06, "S2USDT": -0.06, "S3USDT": -0.06, "S4USDT": -0.06, "S5USDT": -0.06,
			"S6USDT": -0.06, "S7USDT": -0.06, "S8USDT": -0.06, "S9USDT": -0.06, "S10USDT": -0.06,
		},
	}
	rep := fqRunRebalance(b, tg, fqPlanConfig{CapitalFraction: 1, Band: 0.1, MinOrder: 6})
	if rep.Err != nil {
		t.Fatalf("unexpected error: %v", rep.Err)
	}
	longNotional, shortNotional := 0.0, 0.0
	ethOpened := false
	btcOpened := false
	for _, o := range rep.Plan.Orders {
		if o.Side == fqSideLong {
			longNotional += o.Notional
			if o.Notional > 50.5 {
				t.Fatalf("long order %s exceeded 10%% name cap: %.2f", o.Symbol, o.Notional)
			}
			if o.Symbol == "ETHUSDT" {
				ethOpened = true
			}
			if o.Symbol == "BTCUSDT" {
				btcOpened = true
			}
		} else {
			shortNotional += o.Notional
		}
	}
	if btcOpened {
		t.Fatal("BTCUSDT should have been skipped below $100 minNotional")
	}
	if !ethOpened {
		t.Fatalf("ETHUSDT should have been lifted above $20 minNotional and opened; orders=%+v skips=%+v", rep.Plan.Orders, rep.Plan.Skips)
	}
	if math.Abs(longNotional-200.0) > 10.0 {
		t.Fatalf("expected long notional ~200 (40%% of $500), got %.2f", longNotional)
	}
	if math.Abs(shortNotional-300.0) > 5.0 {
		t.Fatalf("expected short notional ~300 (60%% of $500), got %.2f", shortNotional)
	}
	btcSkipped := false
	for _, s := range rep.Plan.Skips {
		if s.Symbol == "BTCUSDT" && strings.Contains(s.Reason, "重分配") {
			btcSkipped = true
		}
	}
	if !btcSkipped {
		t.Fatalf("expected BTCUSDT redistribution skip entry, got skips=%+v", rep.Plan.Skips)
	}

	// 2. Large account ($10,000): zero redistribution, exact original weights preserved.
	largeOut, largeSkips, largeWarns := fqRedistributeUntradableWeights(nil, 10000, f.prices, tg.Weights, 10, false, 0.10, b.FormatQty)
	if len(largeSkips) != 0 || len(largeWarns) != 0 {
		t.Fatalf("expected no redistribution on $10,000 account, got skips=%+v warns=%v", largeSkips, largeWarns)
	}
	if largeOut["BTCUSDT"] != tg.Weights["BTCUSDT"] || largeOut["ETHUSDT"] != tg.Weights["ETHUSDT"] {
		t.Fatalf("expected exact original weights on $10,000 account, got BTC=%v ETH=%v", largeOut["BTCUSDT"], largeOut["ETHUSDT"])
	}
}

func TestFQSmallAccountCrossLegScaleWhenOneSideDepleted(t *testing.T) {
	// $500 equity: 4 longs targeting 40%, but L3 & L4 require $100 minNotional (impossible at 10% cap = $50).
	// Remaining 2 longs cap at 10% each => max 20% achieved (half of 40%).
	// 10 shorts targeting 60% must automatically scale down to 30% so 2:3 long:short ratio is preserved!
	f := &fakeLiveBinanceFutures{
		equity:   500,
		multiPos: true,
		prices: map[string]float64{
			"L1USDT": 10, "L2USDT": 10, "L3USDT": 60000, "L4USDT": 2000,
			"S1USDT": 1, "S2USDT": 1, "S3USDT": 1, "S4USDT": 1, "S5USDT": 1,
			"S6USDT": 1, "S7USDT": 1, "S8USDT": 1, "S9USDT": 1, "S10USDT": 1,
		},
		minNotional: map[string]float64{
			"L3USDT": 100,
			"L4USDT": 100,
		},
	}
	b := newFQFuturesBroker(f, 3, 0.2, 0.2)
	b.live = true
	tg := &quantTargets{
		AsOf:    "2026-11-26",
		Horizon: 3,
		Rule:    quantRule{Name: "ls_invvol_protected_v1", MaxNameWeight: 0.10},
		Weights: map[string]float64{
			"L1USDT": 0.10, "L2USDT": 0.10, "L3USDT": 0.10, "L4USDT": 0.10,
			"S1USDT": -0.06, "S2USDT": -0.06, "S3USDT": -0.06, "S4USDT": -0.06, "S5USDT": -0.06,
			"S6USDT": -0.06, "S7USDT": -0.06, "S8USDT": -0.06, "S9USDT": -0.06, "S10USDT": -0.06,
		},
	}
	rep := fqRunRebalance(b, tg, fqPlanConfig{CapitalFraction: 1, Band: 0.1, MinOrder: 6})
	if rep.Err != nil {
		t.Fatalf("unexpected error: %v", rep.Err)
	}
	longNotional, shortNotional := 0.0, 0.0
	for _, o := range rep.Plan.Orders {
		if o.Side == fqSideLong {
			longNotional += o.Notional
		} else {
			shortNotional += o.Notional
		}
	}
	if math.Abs(longNotional-100.0) > 2.0 {
		t.Fatalf("expected long notional ~100 (20%% cap of 2 tradable longs), got %.2f", longNotional)
	}
	if math.Abs(shortNotional-150.0) > 5.0 {
		t.Fatalf("expected short notional scaled down to ~150 (30%% to match 2:3 L:S ratio), got %.2f", shortNotional)
	}
	if len(rep.Warnings) == 0 || !strings.Contains(rep.Warnings[0], "对称降仓") {
		t.Fatalf("expected cross-leg scaling warning, got %v", rep.Warnings)
	}
}

func TestFQRollingSmallAccountConsolidatesReplacements(t *testing.T) {
	st := fqTestStore(t)
	f := &fakeLiveBinanceFutures{
		equity:   500,
		multiPos: true,
		prices: map[string]float64{
			"BTCUSDT": 60000, "HBARUSDT": 1, "DOGEUSDT": 1, "LINKUSDT": 10,
			"L1USDT": 10, "L2USDT": 10, "S1USDT": 10, "S2USDT": 10, "DECAYUSDT": 10,
		},
		minNotional: map[string]float64{
			"BTCUSDT": 100,
		},
		livePositions: []map[string]interface{}{
			{"symbol": "L1USDT", "side": "long", "positionAmt": 5.0, "entryPrice": 10.0, "markPrice": 10.0},
			{"symbol": "L2USDT", "side": "long", "positionAmt": 5.0, "entryPrice": 10.0, "markPrice": 10.0},
			{"symbol": "S1USDT", "side": "short", "positionAmt": -15.0, "entryPrice": 10.0, "markPrice": 10.0},
			{"symbol": "S2USDT", "side": "short", "positionAmt": -15.0, "entryPrice": 10.0, "markPrice": 10.0},
			{"symbol": "DECAYUSDT", "side": "short", "positionAmt": -2.2, "entryPrice": 10.0, "markPrice": 10.0},
		},
	}
	b := newFQFuturesBroker(f, 3, 0.2, 0.2)
	b.live = true

	dir := t.TempDir()
	off := false
	at := &AutoTrader{
		id:             "fq-rolling-small",
		name:           "fq-rolling-small",
		exchange:       "binance",
		initialBalance: 500,
		store:          st,
		config: AutoTraderConfig{
			ID:             "fq-rolling-small",
			Exchange:       "binance",
			InitialBalance: 500,
			StrategyConfig: &store.StrategyConfig{
				StrategyType: store.StrategyTypeFactorQuant,
				FactorQuantConfig: &store.FactorQuantConfig{
					Market:          store.FactorQuantMarketCrypto,
					AllowLive:       true,
					MinOrderUSDT:    6,
					RegimeTilt:      &off,
					VolAdaptiveStop: &off,
				},
			},
		},
	}
	b.at = at
	if err := st.FactorQuant().SetRebalanced(at.id, "2026-11-24", "r0", "rule-0", fqDay("2026-11-24")); err != nil {
		t.Fatal(err)
	}
	// Day +1 targets (within horizon=3): DECAYUSDT has decayed (pct=0.75 > 0.50);
	// 4 replacement candidates have small 1/3 tranches (< $6), plus BTCUSDT ($100 floor) that must be skipped.
	// Released = $22, surviving = $400, allowed = min(22, 500-400) = $22.
	// Longs are underweight (surviving $100 vs target $250), so HBARUSDT/DOGEUSDT/LINKUSDT should open!
	targetsPath := fqWriteTargetsMap(t, dir, "crypto", "2026-11-25", 3, map[string]float64{
		"L1USDT": 0.10, "L2USDT": 0.10, "BTCUSDT": 0.09, "HBARUSDT": 0.03, "DOGEUSDT": 0.03, "LINKUSDT": 0.03,
		"S1USDT": -0.30, "S2USDT": -0.30,
	}, map[string]float64{
		"L1USDT": 0.90, "L2USDT": 0.90, "BTCUSDT": 0.98, "HBARUSDT": 0.95, "DOGEUSDT": 0.93, "LINKUSDT": 0.91,
		"S1USDT": 0.10, "S2USDT": 0.10, "DECAYUSDT": 0.75,
	}, nil)
	at.config.StrategyConfig.FactorQuantConfig.TargetsPath = targetsPath

	at.factorQuantTick(b, fqDay("2026-11-26"))

	// DECAYUSDT must be closed, BTCUSDT skipped, and >=2 affordable underweight LONG replacements opened.
	openedLongs := 0
	decayStillOpen := false
	totalOpenNotional := 0.0
	for _, p := range f.livePositions {
		sym := p["symbol"].(string)
		amt := math.Abs(p["positionAmt"].(float64))
		px := p["markPrice"].(float64)
		totalOpenNotional += amt * px
		if sym == "DECAYUSDT" {
			decayStillOpen = true
		}
		if sym == "BTCUSDT" {
			t.Fatal("BTCUSDT should not be opened below $100 minNotional")
		}
		if sym == "HBARUSDT" || sym == "DOGEUSDT" || sym == "LINKUSDT" {
			openedLongs++
		}
	}
	if decayStillOpen {
		t.Fatal("expected decayed DECAYUSDT to be closed")
	}
	if openedLongs < 2 {
		t.Fatalf("expected consolidated rolling replacements to open >=2 longs, got %d (positions=%+v calls=%v)", openedLongs, f.livePositions, f.calls)
	}
	if totalOpenNotional > 422.01 {
		t.Fatalf("replacement exceeded allowed budget (400 + 22): got %.2f", totalOpenNotional)
	}
}

func TestFQLiveRiskCheckConsecutiveFailureStreak(t *testing.T) {
	st := fqTestStore(t)
	f := &fakeLiveBinanceFutures{balanceErr: fmt.Errorf("proxyconnect tcp: connection refused")}
	b := newFQFuturesBroker(f, 3, 0.2, 0.2)
	at := &AutoTrader{
		id:             "fq-risk-streak",
		name:           "fq-risk-streak",
		exchange:       "binance",
		initialBalance: 500,
		store:          st,
		config: AutoTraderConfig{
			ID:             "fq-risk-streak",
			Exchange:       "binance",
			InitialBalance: 500,
			StrategyConfig: &store.StrategyConfig{
				StrategyType:      store.StrategyTypeFactorQuant,
				FactorQuantConfig: &store.FactorQuantConfig{Market: store.FactorQuantMarketCrypto, AllowLive: true},
			},
		},
	}
	b.at = at
	now := fqDay("2026-11-27")

	for i := 1; i <= 2; i++ {
		ready, halted := at.factorQuantRiskCheck(b, now)
		if ready || halted {
			t.Fatalf("tick %d: expected (false, false), got (%v, %v)", i, ready, halted)
		}
		if at.fq.riskFailStreak != i || at.fq.riskFailAlerted {
			t.Fatalf("tick %d: streak=%d alerted=%v", i, at.fq.riskFailStreak, at.fq.riskFailAlerted)
		}
	}
	// Tick 3 crosses threshold -> marks riskFailAlerted = true.
	at.factorQuantRiskCheck(b, now)
	if at.fq.riskFailStreak != 3 || !at.fq.riskFailAlerted {
		t.Fatalf("tick 3: expected streak=3 alerted=true, got streak=%d alerted=%v", at.fq.riskFailStreak, at.fq.riskFailAlerted)
	}
	// Tick 4 stays alerted without resetting.
	at.factorQuantRiskCheck(b, now)
	if at.fq.riskFailStreak != 4 || !at.fq.riskFailAlerted {
		t.Fatalf("tick 4: expected streak=4 alerted=true, got streak=%d alerted=%v", at.fq.riskFailStreak, at.fq.riskFailAlerted)
	}

	// Recovery resets both streak and alerted flag.
	f.balanceErr = nil
	ready, halted := at.factorQuantRiskCheck(b, now)
	if !ready || halted {
		t.Fatalf("recovery tick: expected (true, false), got (%v, %v)", ready, halted)
	}
	if at.fq.riskFailStreak != 0 || at.fq.riskFailAlerted {
		t.Fatalf("after recovery: expected streak=0 alerted=false, got streak=%d alerted=%v", at.fq.riskFailStreak, at.fq.riskFailAlerted)
	}
}

func TestFactorQuantHKBrokerLabelsLeverageAndRebalance(t *testing.T) {
	hkPaperCfg := AutoTraderConfig{
		ID:             "fq-hk-paper",
		Name:           "fq-hk-paper",
		Exchange:       "paper",
		InitialBalance: 10000,
		StrategyConfig: fqStrategy(store.FactorQuantMarketHK),
	}
	if err := factorQuantGuard(&hkPaperCfg); err != nil {
		t.Fatalf("expected HK paper config to pass guard, got: %v", err)
	}

	hkNoOptIn := hkPaperCfg
	hkNoOptIn.Exchange = "binance"
	if err := factorQuantGuard(&hkNoOptIn); err == nil || !strings.Contains(err.Error(), "allow_live") {
		t.Fatalf("expected HK binance without allow_live to be rejected, got: %v", err)
	}

	hkLiveCfg := AutoTraderConfig{
		ID:             "fq-hk-live",
		Name:           "fq-hk-live",
		Exchange:       "binance",
		IsCrossMargin:  true,
		InitialBalance: 1000,
		StrategyConfig: &store.StrategyConfig{
			StrategyType: store.StrategyTypeFactorQuant,
			FactorQuantConfig: &store.FactorQuantConfig{
				Market:    store.FactorQuantMarketHK,
				AllowLive: true,
				Leverage:  4,
			},
		},
	}
	if err := factorQuantGuard(&hkLiveCfg); err != nil {
		t.Fatalf("expected HK allow_live on binance to pass guard, got: %v", err)
	}

	// Wrong trader on HK paper must not say "加密".
	atWrong := &AutoTrader{exchange: "paper", config: hkPaperCfg, trader: nil}
	if _, err := atWrong.newFactorQuantBroker(); err == nil || strings.Contains(err.Error(), "加密") {
		t.Fatalf("expected HK paper error without '加密', got: %v", err)
	}

	// HK paper routes to *fqFuturesBroker backed by *paper.PaperFuturesTrader, not fqStockBroker.
	atPaper := &AutoTrader{
		id:       hkPaperCfg.ID,
		name:     hkPaperCfg.Name,
		exchange: "paper",
		config:   hkPaperCfg,
		trader:   &paper.PaperFuturesTrader{},
	}
	if atPaper.isFactorQuantUS() {
		t.Fatal("expected HK paper trader to have isFactorQuantUS() == false")
	}
	paperBroker, err := atPaper.newFactorQuantBroker()
	if err != nil {
		t.Fatalf("newFactorQuantBroker HK paper: %v", err)
	}
	paperFB, ok := paperBroker.(*fqFuturesBroker)
	if !ok || paperFB.live || paperFB.leverage != 3 {
		t.Fatalf("expected paper *fqFuturesBroker with leverage 3, got %T %+v", paperBroker, paperFB)
	}

	st, err := store.New(filepath.Join(t.TempDir(), "fq_hk.db"))
	if err != nil {
		t.Fatal(err)
	}
	defer st.Close()
	if err := factorQuantInitLedger(&hkPaperCfg, st); err != nil {
		t.Fatalf("factorQuantInitLedger HK paper: %v", err)
	}
	if acct, err := st.StockPaper().GetAccount(hkPaperCfg.ID); err != nil || acct != nil {
		t.Fatalf("expected no stock_paper ledger for HK trader, got acct=%+v err=%v", acct, err)
	}

	// HK live routes to live *fqFuturesBroker.
	atLive := &AutoTrader{
		id:       hkLiveCfg.ID,
		name:     hkLiveCfg.Name,
		exchange: "binance",
		config:   hkLiveCfg,
		trader:   &binance.FuturesTrader{},
	}
	liveBroker, err := atLive.newFactorQuantBroker()
	if err != nil {
		t.Fatalf("newFactorQuantBroker HK live: %v", err)
	}
	liveFB, ok := liveBroker.(*fqFuturesBroker)
	if !ok || !liveFB.live || liveFB.leverage != 4 {
		t.Fatalf("expected live *fqFuturesBroker with leverage 4, got %T %+v", liveBroker, liveFB)
	}

	// fqLeverageOf & fqModeLabel & fqBuildRecord labels.
	hkPaperFQ := hkPaperCfg.StrategyConfig.FactorQuantConfig
	if got := fqLeverageOf(hkPaperFQ); got != 3 {
		t.Fatalf("fqLeverageOf(hk paper default) = %d, want 3", got)
	}
	hkPaperLev5 := &store.FactorQuantConfig{Market: store.FactorQuantMarketHK, Leverage: 5}
	if got := fqLeverageOf(hkPaperLev5); got != 5 {
		t.Fatalf("fqLeverageOf(hk paper lev=5) = %d, want 5", got)
	}
	if got := fqModeLabel(hkPaperFQ); got != "港股 模拟合约账户" {
		t.Fatalf("fqModeLabel(hk paper) = %q", got)
	}
	hkLiveFQ := hkLiveCfg.StrategyConfig.FactorQuantConfig
	if got := fqModeLabel(hkLiveFQ); got != "港股 实盘 Binance 永续合约账户" {
		t.Fatalf("fqModeLabel(hk live) = %q", got)
	}
	rec := fqBuildRecord(
		&fqRebalanceReport{
			Targets: &quantTargets{AsOf: "2026-12-01", RunID: "r1", Horizon: 20},
			Before:  &fqAccount{Equity: 1000},
			After:   &fqAccount{Equity: 1000},
		},
		fqDecision{Rebalance: true, Code: fqCodeRebalance, Horizon: 20, Reason: "test"},
		hkLiveFQ, 1000, fqDay("2026-12-01"),
	)
	if !strings.Contains(rec.CoTTrace, "港股 实盘 Binance 永续合约账户") || !strings.Contains(rec.CoTTrace, "实盘 Binance 港股永续合约") {
		t.Fatalf("unexpected HK live record CoTTrace:\n%s", rec.CoTTrace)
	}

	// fqShouldRebalance: HK with horizon=0 follows file horizon=20 and is not weekend-gated.
	asOf := time.Date(2026, 11, 22, 0, 0, 0, 0, time.UTC) // Sunday
	targets := &quantTargets{
		Version:  quantTargetsVersion,
		Market:   store.FactorQuantMarketHK,
		Status:   quantStatusOK,
		AsOf:     "2026-11-22",
		asOfDate: asOf,
		Horizon:  20,
		Weights:  map[string]float64{"TENCENTUSDT": 0.5, "HK0992USDT": -0.5},
	}
	dec := fqShouldRebalance(targets, hkPaperFQ, "", false, fqDay("2026-11-22"))
	if !dec.Rebalance || dec.Horizon != 20 {
		t.Fatalf("expected HK first rebalance with file horizon=20 on Sunday, got %+v", dec)
	}
	decSoon := fqShouldRebalance(targets, hkPaperFQ, "2026-11-10", true, fqDay("2026-11-22"))
	if decSoon.Rebalance || decSoon.Code != fqCodeTooSoon || decSoon.Horizon != 20 {
		t.Fatalf("expected too_soon with gap 12 < 20, got %+v", decSoon)
	}
	decReady := fqShouldRebalance(targets, hkPaperFQ, "2026-11-02", true, fqDay("2026-11-22"))
	if !decReady.Rebalance || decReady.Horizon != 20 {
		t.Fatalf("expected rebalance with gap 20 >= 20, got %+v", decReady)
	}
}
