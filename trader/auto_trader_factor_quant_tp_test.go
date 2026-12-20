package trader

import (
	"errors"
	"math"
	"path/filepath"
	"testing"
	"time"

	"nofx/store"
)

func tpFloat(v float64) *float64 { return &v }

type fakeTPBroker struct {
	acct   *fqAccount
	orders []fqOrder
	step   float64
}

func (b *fakeTPBroker) Account() (*fqAccount, error) {
	return cloneFQAccount(b.acct), nil
}

func (b *fakeTPBroker) Price(symbol string) (float64, error) {
	for _, p := range b.acct.Positions {
		if p.Symbol == symbol {
			return p.Mark, nil
		}
	}
	return 0, nil
}

func (b *fakeTPBroker) FormatQty(_ string, qty, _ float64) (float64, error) {
	step := b.step
	if step <= 0 {
		step = 0.001
	}
	return math.Floor(qty/step) * step, nil
}

func (b *fakeTPBroker) Place(o fqOrder) fqResult {
	b.orders = append(b.orders, o)
	var kept []fqPosition
	for _, p := range b.acct.Positions {
		if p.Symbol == o.Symbol && p.Side == o.Side {
			if o.CloseAll || o.Qty >= p.Qty {
				continue
			}
			p.Qty -= o.Qty
		}
		kept = append(kept, p)
	}
	b.acct.Positions = kept
	return fqResult{Order: o, OK: true, FillQty: o.Qty, FillPrice: o.Price, OrderID: "tp-order"}
}

func newTestFQTraderForTP(t *testing.T, fqCfg *store.FactorQuantConfig) (*AutoTrader, *store.Store) {
	t.Helper()
	st, err := store.New(filepath.Join(t.TempDir(), "fq_tp_test.db"))
	if err != nil {
		t.Fatalf("store.New: %v", err)
	}
	t.Cleanup(func() { _ = st.Close() })
	if err := st.FactorQuant().SetRebalanced("fq-tp-test", "2026-12-16", "run-1", "test-rule", time.Date(2026, 12, 16, 10, 0, 0, 0, time.UTC)); err != nil {
		t.Fatalf("SetRebalanced: %v", err)
	}
	at := &AutoTrader{
		id:             "fq-tp-test",
		name:           "因子量化-测试",
		exchange:       "binance",
		initialBalance: 1000,
		store:          st,
		config: AutoTraderConfig{
			StrategyConfig: &store.StrategyConfig{
				StrategyType:      store.StrategyTypeFactorQuant,
				FactorQuantConfig: fqCfg,
			},
		},
	}
	return at, st
}

func TestFQTakeProfitHalfAt100ThenFullAt200ROE(t *testing.T) {
	at, st := newTestFQTraderForTP(t, &store.FactorQuantConfig{
		Market:               store.FactorQuantMarketCrypto,
		Leverage:             3,
		TakeProfitHalfROEPct: tpFloat(1.0),
		TakeProfitFullROEPct: tpFloat(2.0),
	})
	now := time.Date(2026, 12, 16, 15, 0, 0, 0, time.UTC)

	// 3x leverage, entry=100, mark=152 => entry-margin ROE = ((152-100)/100)*3 = +156% (>= 100%, < 200%)
	broker := &fakeTPBroker{
		step: 0.1,
		acct: &fqAccount{
			Equity:  1500,
			Balance: 1000,
			Positions: []fqPosition{
				{Symbol: "BTCUSDT", Side: fqSideLong, Qty: 10, Entry: 100, Mark: 152, Leverage: 3},
			},
		},
	}

	// Tick 1: triggers 50% partial close (qty=5)
	at.factorQuantTakeProfitCheck(broker, now)
	if len(broker.orders) != 1 {
		t.Fatalf("expected 1 half-TP order, got %d", len(broker.orders))
	}
	if broker.orders[0].Kind != fqKindReduce || broker.orders[0].CloseAll || math.Abs(broker.orders[0].Qty-5.0) > 1e-6 {
		t.Fatalf("unexpected half-TP order: %+v", broker.orders[0])
	}
	if len(broker.acct.Positions) != 1 || math.Abs(broker.acct.Positions[0].Qty-5.0) > 1e-6 {
		t.Fatalf("expected remaining qty 5.0, got %+v", broker.acct.Positions)
	}

	// Tick 2: still at +180% ROE (mark=160) -> must NOT close another 50%
	broker.acct.Positions[0].Mark = 160
	at.factorQuantTakeProfitCheck(broker, now.Add(5*time.Minute))
	if len(broker.orders) != 1 {
		t.Fatalf("expected no duplicate half-TP order, got %d orders", len(broker.orders))
	}

	// Verify durable persistence across restart
	row, err := st.FactorQuant().Get("fq-tp-test")
	if err != nil || row == nil {
		t.Fatalf("Get state: %v", err)
	}
	tp := fqParseTPState(row.TakeProfitState, row.LastAsOf)
	if tp.Stage["BTCUSDT:long"] != fqTPStageHalf {
		t.Fatalf("expected persisted stage=1, got %+v", tp)
	}

	// Tick 3: moves to mark=170 => entry-margin ROE = ((170-100)/100)*3 = +210% (>= 200%) -> closes remaining 100%
	broker.acct.Positions[0].Mark = 170
	at.factorQuantTakeProfitCheck(broker, now.Add(10*time.Minute))
	if len(broker.orders) != 2 {
		t.Fatalf("expected 2nd full-TP order, got %d", len(broker.orders))
	}
	if broker.orders[1].Kind != fqKindClose || !broker.orders[1].CloseAll {
		t.Fatalf("expected CloseAll order at 200%% ROE, got %+v", broker.orders[1])
	}
	if len(broker.acct.Positions) != 0 {
		t.Fatalf("expected position fully closed, got %+v", broker.acct.Positions)
	}

	row, _ = st.FactorQuant().Get("fq-tp-test")
	tp = fqParseTPState(row.TakeProfitState, row.LastAsOf)
	if tp.Stage["BTCUSDT:long"] != fqTPStageFull {
		t.Fatalf("expected persisted stage=2, got %+v", tp)
	}
}

func TestFQTakeProfitShortDirectJumpTo200ROE(t *testing.T) {
	at, _ := newTestFQTraderForTP(t, &store.FactorQuantConfig{
		Market:               store.FactorQuantMarketCrypto,
		Leverage:             3,
		TakeProfitHalfROEPct: tpFloat(1.0),
		TakeProfitFullROEPct: tpFloat(2.0),
	})
	now := time.Date(2026, 12, 16, 15, 0, 0, 0, time.UTC)
	// Short entry=100, mark=33 => +67% price move * 3x = +201% ROE -> direct full close
	broker := &fakeTPBroker{
		step: 0.1,
		acct: &fqAccount{
			Equity: 1500,
			Positions: []fqPosition{
				{Symbol: "ETHUSDT", Side: fqSideShort, Qty: 4, Entry: 100, Mark: 33, Leverage: 3},
			},
		},
	}
	at.factorQuantTakeProfitCheck(broker, now)
	if len(broker.orders) != 1 || broker.orders[0].Kind != fqKindClose || !broker.orders[0].CloseAll || broker.orders[0].Side != fqSideShort {
		t.Fatalf("expected direct full short close, got %+v", broker.orders)
	}
}

func TestFQTakeProfitLocksSameCycleAndResetsNextCycle(t *testing.T) {
	// Stage 1 (50% closed) must block Increase, Stage 2 (100% closed) must block Open
	plan := fqPlanOrders(fqPlanInput{
		Positions: []fqPosition{
			{Symbol: "AAA", Side: fqSideLong, Qty: 5, Entry: 100, Mark: 100},
		},
		Equity:          2000,
		Prices:          map[string]float64{"AAA": 100, "BBB": 100, "CCC": 100},
		Weights:         map[string]float64{"AAA": 0.5, "BBB": 0.25, "CCC": 0.25},
		CapitalFraction: 1,
		Band:            0.1,
		MinOrder:        10,
		TPLocked: map[string]int{
			"AAA:long": fqTPStageHalf,
			"BBB:long": fqTPStageFull,
		},
	})
	for _, o := range plan.Orders {
		if o.Symbol == "AAA" || o.Symbol == "BBB" {
			t.Fatalf("locked symbol %s should not generate open/increase order: %+v", o.Symbol, o)
		}
	}
	if len(plan.Orders) != 1 || plan.Orders[0].Symbol != "CCC" {
		t.Fatalf("expected only unlocked CCC order, got %+v", plan.Orders)
	}

	// Next cycle (different as_of) must reset lock cleanly
	encoded := fqEncodeTPState(fqTPState{AsOf: "2026-12-16", Stage: map[string]int{"AAA:long": fqTPStageFull}})
	nextCycle := fqParseTPState(encoded, "2026-12-21")
	if len(nextCycle.Stage) != 0 {
		t.Fatalf("expected empty TP state for new rebalance cycle, got %+v", nextCycle)
	}
}

func TestFQTakeProfitConfigValidationAndDisable(t *testing.T) {
	// Default (nil pointers) MUST be OFF (0).
	defaultAt, _ := newTestFQTraderForTP(t, &store.FactorQuantConfig{
		Market:   store.FactorQuantMarketCrypto,
		Leverage: 3,
	})
	defaultBroker := &fakeTPBroker{
		step: 0.1,
		acct: &fqAccount{
			Equity: 2000,
			Positions: []fqPosition{
				{Symbol: "BTCUSDT", Side: fqSideLong, Qty: 10, Entry: 100, Mark: 350, Leverage: 3},
			},
		},
	}
	defaultAt.factorQuantTakeProfitCheck(defaultBroker, time.Date(2026, 12, 16, 15, 0, 0, 0, time.UTC))
	if len(defaultBroker.orders) != 0 {
		t.Fatalf("expected no TP orders with nil default thresholds (OFF), got %+v", defaultBroker.orders)
	}

	zero := 0.0
	at, _ := newTestFQTraderForTP(t, &store.FactorQuantConfig{
		Market:               store.FactorQuantMarketCrypto,
		Leverage:             3,
		TakeProfitHalfROEPct: &zero,
		TakeProfitFullROEPct: &zero,
	})
	broker := &fakeTPBroker{
		step: 0.1,
		acct: &fqAccount{
			Equity: 2000,
			Positions: []fqPosition{
				{Symbol: "BTCUSDT", Side: fqSideLong, Qty: 10, Entry: 100, Mark: 250, Leverage: 3},
			},
		},
	}
	at.factorQuantTakeProfitCheck(broker, time.Date(2026, 12, 16, 15, 0, 0, 0, time.UTC))
	if len(broker.orders) != 0 {
		t.Fatalf("expected no TP orders when explicitly disabled, got %+v", broker.orders)
	}

	half, badFull := 1.5, 1.0
	badCfg := &store.FactorQuantConfig{
		Market:               store.FactorQuantMarketCrypto,
		TakeProfitHalfROEPct: &half,
		TakeProfitFullROEPct: &badFull,
	}
	if err := badCfg.Validate(); err == nil {
		t.Fatalf("expected validation error when full <= half")
	}
}

type fakeTPMinNotionalBroker struct {
	fakeTPBroker
	minNotional float64
}

func (b *fakeTPMinNotionalBroker) FormatQty(symbol string, qty, price float64) (float64, error) {
	v, err := b.fakeTPBroker.FormatQty(symbol, qty, price)
	if err != nil || v <= 0 {
		return v, err
	}
	if b.minNotional > 0 && v*price < b.minNotional {
		return 0, nil
	}
	return v, nil
}

func (b *fakeTPMinNotionalBroker) FormatReduceQty(symbol string, qty float64) (float64, error) {
	return b.fakeTPBroker.FormatQty(symbol, qty, 0)
}

func TestFQTakeProfitEntryMarginROEAndBypassesMinNotionalOnReduce(t *testing.T) {
	at, _ := newTestFQTraderForTP(t, &store.FactorQuantConfig{
		Market:               store.FactorQuantMarketUS,
		Leverage:             3,
		TakeProfitHalfROEPct: tpFloat(1.0),
		TakeProfitFullROEPct: tpFloat(2.0),
	})
	// Wednesday 11:00 ET (16:00 UTC) => US 5x23 market open
	now := time.Date(2026, 12, 16, 16, 0, 0, 0, time.UTC)

	// Entry-margin ROE at 3x leverage:
	// MSTRUSDT short: entry=84.95, mark=52.0835, qty=0.19 => +116.07% (>= 100%); half qty=0.09 ($4.69 < $5 MIN_NOTIONAL)
	// BMNRUSDT short: entry=14.27, mark=10.20, qty=1.06 => +85.56% (< 100%, untouched under entry margin)
	// LITEUSDT long:  entry=494.30, mark=601.12, qty=0.03 => +64.83% (< 100%, untouched)
	broker := &fakeTPMinNotionalBroker{
		minNotional: 5.0,
		fakeTPBroker: fakeTPBroker{
			step: 0.01,
			acct: &fqAccount{
				Equity: 500,
				Positions: []fqPosition{
					{Symbol: "MSTRUSDT", Side: fqSideShort, Qty: 0.19, Entry: 84.95, Mark: 52.0835, Unrealized: 6.244635, Leverage: 3},
					{Symbol: "BMNRUSDT", Side: fqSideShort, Qty: 1.06, Entry: 14.27, Mark: 10.20, Unrealized: 4.3142, Leverage: 3},
					{Symbol: "LITEUSDT", Side: fqSideLong, Qty: 0.03, Entry: 494.30, Mark: 601.12, Unrealized: 3.2046, Leverage: 3},
				},
			},
		},
	}

	at.factorQuantTakeProfitCheck(broker, now)
	if len(broker.orders) != 1 {
		t.Fatalf("expected 1 half-TP order (MSTRUSDT only under entry margin), got %d: %+v", len(broker.orders), broker.orders)
	}
	if broker.orders[0].Symbol != "MSTRUSDT" || broker.orders[0].Kind != fqKindReduce || math.Abs(broker.orders[0].Qty-0.09) > 1e-6 {
		t.Fatalf("unexpected MSTRUSDT half-TP order: %+v", broker.orders[0])
	}
}

func TestFQTakeProfitEntryMarginReachableAt1xAnd2xLong(t *testing.T) {
	// Under old mark-margin formula, a long at 1x could never reach 100% ROE
	// and a long at 2x could never reach 200% ROE. Entry margin fixes both.
	pos1xHalf := fqPosition{Symbol: "AAA", Side: fqSideLong, Qty: 1, Entry: 100, Mark: 200, Leverage: 1}
	if got := fqPositionROE(pos1xHalf, 1, false); math.Abs(got-1.0) > 1e-9 {
		t.Fatalf("1x long mark=200 entry=100 ROE = %.6f, want 1.0", got)
	}
	pos1xFull := fqPosition{Symbol: "AAA", Side: fqSideLong, Qty: 1, Entry: 100, Mark: 300, Leverage: 1}
	if got := fqPositionROE(pos1xFull, 1, false); math.Abs(got-2.0) > 1e-9 {
		t.Fatalf("1x long mark=300 entry=100 ROE = %.6f, want 2.0", got)
	}
	pos2xHalf := fqPosition{Symbol: "BBB", Side: fqSideLong, Qty: 1, Entry: 100, Mark: 150, Leverage: 2}
	if got := fqPositionROE(pos2xHalf, 2, false); math.Abs(got-1.0) > 1e-9 {
		t.Fatalf("2x long mark=150 entry=100 ROE = %.6f, want 1.0", got)
	}
	pos2xFull := fqPosition{Symbol: "BBB", Side: fqSideLong, Qty: 1, Entry: 100, Mark: 200, Leverage: 2}
	if got := fqPositionROE(pos2xFull, 2, false); math.Abs(got-2.0) > 1e-9 {
		t.Fatalf("2x long mark=200 entry=100 ROE = %.6f, want 2.0", got)
	}
}

type uncertainTPBroker struct {
	fakeTPBroker
	st             *store.Store
	uncertainSyms  map[string]bool
	seenStageInDB  map[string]int
	onPlaceSecond  string
	placeCallCount int
}

func (b *uncertainTPBroker) Place(o fqOrder) fqResult {
	b.placeCallCount++
	if b.placeCallCount == 2 && b.onPlaceSecond != "" && b.st != nil {
		if row, err := b.st.FactorQuant().Get("fq-tp-test"); err == nil && row != nil {
			tp := fqParseTPState(row.TakeProfitState, row.LastAsOf)
			b.seenStageInDB[b.onPlaceSecond] = tp.Stage[b.onPlaceSecond]
		}
	}
	b.orders = append(b.orders, o)
	if b.uncertainSyms[o.Symbol] {
		return fqResult{Order: o, OK: false, Uncertain: true, Err: "submit unknown timeout"}
	}
	return b.fakeTPBroker.Place(o)
}

func TestFQTakeProfitSubmitUnknownLocksAndPersistsImmediately(t *testing.T) {
	at, st := newTestFQTraderForTP(t, &store.FactorQuantConfig{
		Market:               store.FactorQuantMarketCrypto,
		Leverage:             2,
		TakeProfitHalfROEPct: tpFloat(1.0),
		TakeProfitFullROEPct: tpFloat(2.0),
	})
	at.fqUpdatePeakMark("FULLUSDT", fqSideLong, 100, 220)
	broker := &uncertainTPBroker{
		st:            st,
		uncertainSyms: map[string]bool{"HALFUSDT": true, "FULLUSDT": true},
		seenStageInDB: map[string]int{},
		onPlaceSecond: "FULLUSDT:long",
		fakeTPBroker: fakeTPBroker{
			step: 0.1,
			acct: &fqAccount{
				Equity: 1000,
				Positions: []fqPosition{
					// 2x long entry=100 mark=220 => +240% ROE -> full TP (Uncertain)
					{Symbol: "FULLUSDT", Side: fqSideLong, Qty: 4, Entry: 100, Mark: 220, Leverage: 2},
					// 2x long entry=100 mark=160 => +120% ROE -> half TP (Uncertain)
					{Symbol: "HALFUSDT", Side: fqSideLong, Qty: 4, Entry: 100, Mark: 160, Leverage: 2},
				},
			},
		},
	}

	now := time.Date(2026, 12, 16, 15, 0, 0, 0, time.UTC)
	at.factorQuantTakeProfitCheck(broker, now)
	if len(broker.orders) != 2 {
		t.Fatalf("expected 2 TP attempts (full + half), got %d", len(broker.orders))
	}
	// Verify first order's stage was already persisted to SQLite BEFORE the second order ran.
	if broker.seenStageInDB["FULLUSDT:long"] != fqTPStageFull {
		t.Fatalf("expected FULLUSDT:long stage=2 persisted before 2nd order, got %d", broker.seenStageInDB["FULLUSDT:long"])
	}
	// Peak mark must NOT be cleared on uncertain full TP (position may still be open).
	at.fq.mu.Lock()
	_, peakKept := at.fq.peaks["FULLUSDT:long"]
	at.fq.mu.Unlock()
	if !peakKept {
		t.Fatal("expected peak mark preserved when full TP returned Uncertain")
	}

	row, err := st.FactorQuant().Get("fq-tp-test")
	if err != nil || row == nil {
		t.Fatalf("Get state: %v", err)
	}
	tp := fqParseTPState(row.TakeProfitState, row.LastAsOf)
	if tp.Stage["FULLUSDT:long"] != fqTPStageFull || tp.Stage["HALFUSDT:long"] != fqTPStageHalf {
		t.Fatalf("unexpected persisted stages: %+v", tp.Stage)
	}

	// Next tick must NOT re-submit either TP order.
	at.factorQuantTakeProfitCheck(broker, now.Add(5*time.Minute))
	if len(broker.orders) != 2 {
		t.Fatalf("expected uncertain TP stages to suppress duplicate orders on next tick, got %d orders", len(broker.orders))
	}
}

type trimThenRefreshBroker struct {
	fakeTPBroker
	acctCalls  int
	failAfter  int // if > 0, Account() returns error on call == failAfter
	nilAfter   int // if > 0, Account() returns (nil, nil) on call == nilAfter
	trimOrders []fqOrder
	tpOrders   []fqOrder
}

func (b *trimThenRefreshBroker) Account() (*fqAccount, error) {
	b.acctCalls++
	if b.failAfter > 0 && b.acctCalls == b.failAfter {
		return nil, errors.New("post-trim refresh failed")
	}
	if b.nilAfter > 0 && b.acctCalls == b.nilAfter {
		return nil, nil
	}
	return cloneFQAccount(b.acct), nil
}

func (b *trimThenRefreshBroker) Place(o fqOrder) fqResult {
	res := b.fakeTPBroker.Place(o)
	if o.Kind == fqKindReduce && o.Qty == 3.0 {
		b.trimOrders = append(b.trimOrders, o)
	} else {
		b.tpOrders = append(b.tpOrders, o)
	}
	return res
}

func TestFQDrawdownTrimRefreshesAccountBeforeTPAndSkipsOnFailure(t *testing.T) {
	makeCase := func(failAfter, nilAfter int) (*AutoTrader, *trimThenRefreshBroker) {
		at, st := newTestFQTraderForTP(t, &store.FactorQuantConfig{
			Market:               store.FactorQuantMarketCrypto,
			Leverage:             2,
			TakeProfitHalfROEPct: tpFloat(1.0),
			TakeProfitFullROEPct: tpFloat(2.0),
		})
		if err := st.FactorQuant().SetPeakEquity("fq-tp-test", 1000); err != nil {
			t.Fatalf("SetPeakEquity: %v", err)
		}
		if err := st.FactorQuant().SetDrawdownTrim("fq-tp-test", 1.0, 0.7, `{"BTCUSDT:long":7}`); err != nil {
			t.Fatalf("SetDrawdownTrim: %v", err)
		}
		broker := &trimThenRefreshBroker{
			failAfter: failAfter,
			nilAfter:  nilAfter,
			fakeTPBroker: fakeTPBroker{
				step: 0.1,
				acct: &fqAccount{
					Equity:  900,
					Balance: 900,
					Positions: []fqPosition{
						// 2x long entry=100 mark=160 => +120% ROE (triggers half-TP after trim from 10 -> 7)
						{Symbol: "BTCUSDT", Side: fqSideLong, Qty: 10, Entry: 100, Mark: 160, Leverage: 2},
					},
				},
			},
		}
		return at, broker
	}

	now := time.Date(2026, 12, 16, 15, 0, 0, 0, time.UTC)

	// Case 1: Refresh succeeds -> TP sees post-trim qty=7 (halfQty=3.5), NOT pre-trim qty=10 (halfQty=5).
	at1, b1 := makeCase(0, 0)
	acct1, ready1, halted1 := at1.factorQuantRiskCheckWithAccount(b1, now)
	if !ready1 || halted1 || acct1 == nil {
		t.Fatalf("expected ready=true halted=false non-nil acct, got ready=%v halted=%v acct=%v", ready1, halted1, acct1)
	}
	if len(acct1.Positions) != 1 || math.Abs(acct1.Positions[0].Qty-7.0) > 1e-6 {
		t.Fatalf("expected refreshed post-trim qty=7, got %+v", acct1.Positions)
	}
	at1.factorQuantTakeProfitCheckWithAccount(b1, acct1, now)
	if len(b1.tpOrders) != 1 || math.Abs(b1.tpOrders[0].Qty-3.5) > 1e-6 {
		t.Fatalf("expected half-TP qty=3.5 off post-trim qty=7, got %+v", b1.tpOrders)
	}

	// Case 2: Post-trim refresh returns error -> factorQuantRiskCheckWithAccount returns nil acct
	// and factorQuantTick skips TP completely without placing TP orders or calling Account() for TP.
	at2, b2 := makeCase(2, 0)
	at2.factorQuantTick(b2, now)
	if len(b2.trimOrders) != 1 {
		t.Fatalf("expected 1 trim order, got %d", len(b2.trimOrders))
	}
	if len(b2.tpOrders) != 0 {
		t.Fatalf("expected TP skipped on post-trim refresh error, got %+v", b2.tpOrders)
	}

	// Case 3: Post-trim refresh returns (nil, nil) -> returns nil acct and skips TP.
	at3, b3 := makeCase(0, 2)
	acct3, ready3, halted3 := at3.factorQuantRiskCheckWithAccount(b3, now)
	if !ready3 || halted3 || acct3 != nil {
		t.Fatalf("expected (nil, true, false) on nil post-trim refresh, got (%v, %v, %v)", acct3, ready3, halted3)
	}
}
