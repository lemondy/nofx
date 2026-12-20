package trader

import (
	"fmt"
	"hash/fnv"
	"math"
	"path/filepath"
	"testing"
	"time"

	"nofx/store"
)

// dstRng is a deterministic splitmix64 PRNG for single-seed chaos simulation.
type dstRng struct {
	state uint64
}

func newDstRng(seed uint64) *dstRng {
	if seed == 0 {
		seed = 0x9e3779b97f4a7c15
	}
	return &dstRng{state: seed}
}

func (r *dstRng) nextU64() uint64 {
	r.state += 0x9e3779b97f4a7c15
	z := r.state
	z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9
	z = (z ^ (z >> 27)) * 0x94d049bb133111eb
	return z ^ (z >> 31)
}

func (r *dstRng) chanceBps(bps uint64) bool {
	return (r.nextU64() % 10000) < bps
}

type dstFaultCounts struct {
	accountErrs      int
	http429          int
	submitUnknown    int
	cancelFillRaces  int
	restartsInjected int
}

type dstChaosBroker struct {
	rng     *dstRng
	faults  *dstFaultCounts
	acct    *fqAccount
	step    float64
	tpFills map[string]int // symbol:side -> number of half-TP fills executed
}

func (b *dstChaosBroker) Account() (*fqAccount, error) {
	if b.rng.chanceBps(1200) {
		b.faults.accountErrs++
		return nil, fmt.Errorf("injected TLS handshake timeout")
	}
	return cloneFQAccount(b.acct), nil
}

func (b *dstChaosBroker) Price(symbol string) (float64, error) {
	for _, p := range b.acct.Positions {
		if p.Symbol == symbol {
			return p.Mark, nil
		}
	}
	return 100, nil
}

func (b *dstChaosBroker) FormatQty(_ string, qty, _ float64) (float64, error) {
	return b.FormatReduceQty("", qty)
}

func (b *dstChaosBroker) FormatReduceQty(_ string, qty float64) (float64, error) {
	return math.Floor(qty/b.step) * b.step, nil
}

func (b *dstChaosBroker) Place(o fqOrder) fqResult {
	if b.rng.chanceBps(1500) {
		b.faults.http429++
		return fqResult{Order: o, OK: false, Err: "HTTP 429 rate limit exceeded"}
	}
	// Apply fill to simulated exchange state
	var kept []fqPosition
	for _, p := range b.acct.Positions {
		if p.Symbol == o.Symbol && p.Side == o.Side {
			if o.CloseAll || o.Qty >= p.Qty {
				continue
			}
			p.Qty -= o.Qty
			if o.Kind == fqKindReduce {
				b.tpFills[o.Symbol+":"+o.Side]++
			}
		}
		kept = append(kept, p)
	}
	b.acct.Positions = kept
	return fqResult{Order: o, OK: true, FillQty: o.Qty, FillPrice: o.Price, OrderID: "dst-fill"}
}

func runDstSeed(t *testing.T, seed uint64, steps int) (stateHash uint64, faults dstFaultCounts) {
	t.Helper()
	rng := newDstRng(seed)
	dbPath := filepath.Join(t.TempDir(), fmt.Sprintf("dst_%d.db", seed))
	st, err := store.New(dbPath)
	if err != nil {
		t.Fatalf("store.New: %v", err)
	}
	defer func() { _ = st.Close() }()

	baseTime := time.Date(2026, 12, 16, 15, 0, 0, 0, time.UTC)
	if err := st.FactorQuant().SetRebalanced("fq-dst", "2026-12-16", "dst-run", "dst-rule", baseTime); err != nil {
		t.Fatalf("SetRebalanced: %v", err)
	}

	makeTrader := func() *AutoTrader {
		halfTP, fullTP := 1.0, 2.0
		return &AutoTrader{
			id:             "fq-dst",
			name:           "FQ-DST",
			exchange:       "binance",
			initialBalance: 1000,
			store:          st,
			config: AutoTraderConfig{
				StrategyConfig: &store.StrategyConfig{
					StrategyType: store.StrategyTypeFactorQuant,
					FactorQuantConfig: &store.FactorQuantConfig{
						Market:               store.FactorQuantMarketCrypto,
						Leverage:             3,
						TakeProfitHalfROEPct: &halfTP,
						TakeProfitFullROEPct: &fullTP,
					},
				},
			},
		}
	}

	at := makeTrader()
	broker := &dstChaosBroker{
		rng:     rng,
		faults:  &faults,
		step:    0.01,
		tpFills: map[string]int{},
		acct: &fqAccount{
			Equity:  1200,
			Balance: 1000,
			Positions: []fqPosition{
				{Symbol: "BTCUSDT", Side: fqSideLong, Qty: 1.0, Entry: 100, Mark: 120, Leverage: 3},
				{Symbol: "MSTRUSDT", Side: fqSideShort, Qty: 0.20, Entry: 100, Mark: 65, Leverage: 3},
			},
		},
	}

	ledger := newFQExposureLedger(1000.0)
	h := fnv.New64a()

	for step := 0; step < steps; step++ {
		now := baseTime.Add(time.Duration(step) * 5 * time.Minute)

		// Advance synthetic marks so positions cross 100% ROE and eventually 200% ROE
		for i := range broker.acct.Positions {
			p := &broker.acct.Positions[i]
			if p.Side == fqSideLong {
				p.Mark = 120 + float64(step)*4.5
				p.Unrealized = (p.Mark - p.Entry) * p.Qty
			} else {
				p.Mark = math.Max(25.0, 65.0-float64(step)*0.8)
				p.Unrealized = (p.Entry - p.Mark) * p.Qty
			}
		}

		// Exercise exposure reservation ledger under cancel-fill races & SubmitUnknown
		orderKey := fmt.Sprintf("ord-%d", step)
		rel, ok := ledger.Reserve(orderKey, "ETHUSDT", fqSideLong, 200.0, false)
		if !ok {
			t.Fatalf("seed=%d step=%d: unexpected reserve failure (reserved=%.2f)", seed, step, ledger.ReservedTotal())
		}
		if rng.chanceBps(2000) {
			faults.cancelFillRaces++
			ledger.MarkPendingCancel(orderKey)
			// Must NOT release before terminal confirmation
			if ledger.ReleaseOnReconciled(orderKey, false) {
				t.Fatalf("seed=%d step=%d: released pending-cancel reservation without terminal confirmation", seed, step)
			}
			if ledger.ReservedTotal() < 200.0-1e-9 {
				t.Fatalf("seed=%d step=%d: exposure leaked during pending cancel", seed, step)
			}
			ledger.ReleaseOnReconciled(orderKey, true)
		} else if rng.chanceBps(1500) {
			faults.submitUnknown++
			ledger.MarkUncertain(orderKey)
			if ledger.ReservedTotal() < 200.0-1e-9 {
				t.Fatalf("seed=%d step=%d: exposure leaked during SubmitUnknown", seed, step)
			}
			ledger.ReleaseOnReconciled(orderKey, true)
		} else {
			rel()
			rel() // idempotency check: second call must not underflow
		}

		// Inject process crash + cold restart from SQLite
		if rng.chanceBps(1000) {
			faults.restartsInjected++
			at = makeTrader()
		}

		// Execute real factor_quant TP tick
		at.factorQuantTakeProfitCheck(broker, now)

		// Invariant 1: No negative or leaked exposure after drain
		if ledger.ReservedTotal() != 0 || ledger.ActiveCount() != 0 {
			t.Fatalf("seed=%d step=%d: exposure leak after drain: sum=%.4f count=%d", seed, step, ledger.ReservedTotal(), ledger.ActiveCount())
		}
		// Invariant 2: Half-TP never fires more than once per symbol:side in the same cycle
		for symSide, cnt := range broker.tpFills {
			if cnt > 1 {
				t.Fatalf("seed=%d step=%d: duplicate half-TP on %s (count=%d)", seed, step, symSide, cnt)
			}
		}

		fmt.Fprintf(h, "%d:%d:%d;", step, len(broker.acct.Positions), broker.tpFills["BTCUSDT:long"]+broker.tpFills["MSTRUSDT:short"])
	}

	// Invariant 3: After 60 steps (both positions well above +200% ROE), both must converge to fully closed
	if len(broker.acct.Positions) != 0 {
		t.Fatalf("seed=%d: expected all >=200%% ROE positions closed after chaos recovery, remaining=%+v", seed, broker.acct.Positions)
	}
	row, err := st.FactorQuant().Get("fq-dst")
	if err != nil || row == nil {
		t.Fatalf("seed=%d: Get state: %v", seed, err)
	}
	tp := fqParseTPState(row.TakeProfitState, row.LastAsOf)
	if tp.Stage["BTCUSDT:long"] != fqTPStageFull || tp.Stage["MSTRUSDT:short"] != fqTPStageFull {
		t.Fatalf("seed=%d: expected stage=2 for both symbols, got %+v", seed, tp)
	}
	return h.Sum64(), faults
}

func TestFQDeterministicChaosSweep(t *testing.T) {
	seeds := []uint64{42, 1337, 20261217}
	for _, seed := range seeds {
		hash1, f1 := runDstSeed(t, seed, 60)
		hash2, f2 := runDstSeed(t, seed, 60)
		if hash1 != hash2 || f1 != f2 {
			t.Fatalf("seed=%d non-deterministic: (%x,%+v) != (%x,%+v)", seed, hash1, f1, hash2, f2)
		}
		t.Logf("DST seed=%d PASSED hash=%016x faults=%+v", seed, hash1, f1)
	}
}

type uncertainTestBroker struct {
	acct         *fqAccount
	prices       map[string]float64
	placed       []fqOrder
	uncertainSym string
}

func (b *uncertainTestBroker) Account() (*fqAccount, error) { return cloneFQAccount(b.acct), nil }
func (b *uncertainTestBroker) Price(sym string) (float64, error) {
	return b.prices[sym], nil
}
func (b *uncertainTestBroker) FormatQty(_ string, qty, _ float64) (float64, error) {
	return math.Floor(qty*100) / 100, nil
}
func (b *uncertainTestBroker) Place(o fqOrder) fqResult {
	b.placed = append(b.placed, o)
	if o.Symbol == b.uncertainSym && o.opens() {
		return fqResult{Order: o, OK: false, Err: "submit unknown timeout", Uncertain: true}
	}
	return fqResult{Order: o, OK: true, FillQty: o.Qty, FillPrice: o.Price, OrderID: "ok-1"}
}

func TestFQRunRebalanceExposureLedgerSubmitUnknownAndSnapshotRelease(t *testing.T) {
	at, _ := newTestFQTraderForTP(t, &store.FactorQuantConfig{
		Market:   store.FactorQuantMarketCrypto,
		Leverage: 3,
	})
	ledger := at.fqExposureLedger()
	ledger.SetMaxBudget(1000.0)

	broker := &uncertainTestBroker{
		uncertainSym: "AAAUSDT",
		prices:       map[string]float64{"AAAUSDT": 100, "BBBUSDT": 100, "CCCUSDT": 100},
		acct: &fqAccount{
			Equity:  1000,
			Balance: 1000,
			Positions: []fqPosition{
				// Existing position to be closed (risk-reducing must NEVER be blocked)
				{Symbol: "CCCUSDT", Side: fqSideLong, Qty: 2, Entry: 100, Mark: 100, Leverage: 3},
			},
		},
	}
	targets := &quantTargets{
		AsOf:    "2026-12-17",
		Status:  "ok",
		Horizon: 3,
		Weights: map[string]float64{
			"AAAUSDT": 0.60, // $600 -> returns Uncertain -> stays reserved!
			"BBBUSDT": 0.60, // $600 -> 600+600 > 1000 -> MUST be blocked by ledger!
		},
	}
	cfg := at.fqPlanConfig(at.config.StrategyConfig.FactorQuantConfig)
	cfg.CapitalFraction = 1.0
	rep := fqRunRebalance(broker, targets, cfg)

	// CCC close + AAA uncertain open executed; BBB open MUST have been blocked before reaching broker.Place
	if len(broker.placed) != 2 {
		t.Fatalf("expected exactly 2 broker.Place calls (CCC close + AAA uncertain), got %d: %+v", len(broker.placed), broker.placed)
	}
	if broker.placed[0].Symbol != "CCCUSDT" || broker.placed[0].Kind != fqKindClose {
		t.Fatalf("expected CCCUSDT close first, got %+v", broker.placed[0])
	}
	if broker.placed[1].Symbol != "AAAUSDT" || !broker.placed[1].opens() {
		t.Fatalf("expected AAAUSDT open second, got %+v", broker.placed[1])
	}
	if math.Abs(ledger.ReservedTotal()-600.0) > 1e-6 || ledger.ActiveCount() != 1 {
		t.Fatalf("expected $600 uncertain reservation retained, got sum=%.2f count=%d", ledger.ReservedTotal(), ledger.ActiveCount())
	}
	// Verify BBB appears as rejected in rep.Results
	foundBlocked := false
	for _, r := range rep.Results {
		if r.Order.Symbol == "BBBUSDT" && !r.OK {
			foundBlocked = true
		}
	}
	if !foundBlocked {
		t.Fatalf("expected BBBUSDT blocked result in rep.Results: %+v", rep.Results)
	}

	// Next tick: bare Account() snapshot in factorQuantRiskCheckWithAccount must NOT blindly
	// drop SubmitUnknown reservations; they remain reserved until ReleaseOnReconciled(key, true).
	_, ready, halted := at.factorQuantRiskCheckWithAccount(broker, time.Date(2026, 12, 17, 1, 0, 0, 0, time.UTC))
	if !ready || halted {
		t.Fatalf("expected ready=true halted=false, got ready=%v halted=%v", ready, halted)
	}
	if math.Abs(ledger.ReservedTotal()-600.0) > 1e-6 || ledger.ActiveCount() != 1 {
		t.Fatalf("expected uncertain reservation retained after bare snapshot, got sum=%.2f count=%d", ledger.ReservedTotal(), ledger.ActiveCount())
	}
	if n := ledger.ReleaseUncertainOnSnapshot(); n != 0 {
		t.Fatalf("ReleaseUncertainOnSnapshot must not blindly drop uncertain reservations, released=%d", n)
	}
	keys := ledger.UncertainKeys()
	if len(keys) != 1 {
		t.Fatalf("expected 1 uncertain key, got %v", keys)
	}
	if ledger.ReleaseOnReconciled(keys[0], false) {
		t.Fatal("ReleaseOnReconciled(false) must not release")
	}
	if !ledger.ReleaseOnReconciled(keys[0], true) {
		t.Fatal("ReleaseOnReconciled(true) failed to release uncertain reservation")
	}
	if ledger.ReservedTotal() != 0 || ledger.ActiveCount() != 0 {
		t.Fatalf("expected uncertain reservation released after authoritative reconciliation, got sum=%.2f count=%d", ledger.ReservedTotal(), ledger.ActiveCount())
	}
}

func TestFQExposureLedgerNo2xFloorAndSeedsBaseExposure(t *testing.T) {
	at, _ := newTestFQTraderForTP(t, &store.FactorQuantConfig{
		Market:   store.FactorQuantMarketCrypto,
		Leverage: 1,
	})
	broker := &uncertainTestBroker{
		prices: map[string]float64{"AAAUSDT": 100, "BBBUSDT": 100},
		acct: &fqAccount{
			Equity:   1000,
			Balance:  1000,
			Exposure: 800,
			Positions: []fqPosition{
				{Symbol: "CCCUSDT", Side: fqSideLong, Qty: 8, Entry: 100, Mark: 100, Leverage: 1},
			},
		},
	}
	_, ready, halted := at.factorQuantRiskCheckWithAccount(broker, time.Date(2026, 12, 17, 1, 0, 0, 0, time.UTC))
	if !ready || halted {
		t.Fatalf("expected ready=true halted=false, got ready=%v halted=%v", ready, halted)
	}
	ledger := at.fqExposureLedger()
	if math.Abs(ledger.BaseExposure()-800.0) > 1e-6 {
		t.Fatalf("expected baseExposure seeded to 800, got %.2f", ledger.BaseExposure())
	}
	// With Leverage=1 and Equity=1000, maxBudget must be 1000 (NOT silently floored to 2000).
	if _, ok := ledger.Reserve("over", "AAAUSDT", fqSideLong, 300.0, false); ok {
		t.Fatal("expected Reserve(300) blocked when baseExposure=800 and maxBudget=1000 (1x lev)")
	}
	rel, ok := ledger.Reserve("fit", "AAAUSDT", fqSideLong, 200.0, false)
	if !ok {
		t.Fatal("expected Reserve(200) allowed when baseExposure=800 and maxBudget=1000 (1x lev)")
	}
	rel()

	// Sequential confirmed opens inside fqRunRebalance must count toward maxBudget via AddBaseExposure.
	freshBroker := &uncertainTestBroker{
		prices: map[string]float64{"AAAUSDT": 100, "BBBUSDT": 100},
		acct:   &fqAccount{Equity: 1000, Balance: 1000},
	}
	cfg := at.fqPlanConfig(at.config.StrategyConfig.FactorQuantConfig)
	cfg.CapitalFraction = 1.0
	cfg.ExposureLedger = newFQExposureLedger(1000.0)
	rep := fqRunRebalance(freshBroker, &quantTargets{
		AsOf:    "2026-12-17",
		Status:  "ok",
		Horizon: 3,
		Weights: map[string]float64{"AAAUSDT": 0.60, "BBBUSDT": 0.60},
	}, cfg)
	if len(freshBroker.placed) != 1 {
		t.Fatalf("expected second sequential open blocked after first $600 fill, got %d orders: %+v", len(freshBroker.placed), freshBroker.placed)
	}
	blocked := false
	for _, r := range rep.Results {
		if !r.OK && r.Order.Symbol != freshBroker.placed[0].Symbol {
			blocked = true
		}
	}
	if !blocked {
		t.Fatalf("expected blocked result for second open in rep.Results: %+v", rep.Results)
	}
}
