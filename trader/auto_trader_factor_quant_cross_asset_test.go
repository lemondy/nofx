package trader

import (
	"context"
	"math"
	"testing"
	"time"

	"nofx/store"
)

func TestFactorQuantCrossAssetValidationAndTargets(t *testing.T) {
	cfg := &store.FactorQuantConfig{Market: store.FactorQuantMarketCrossAsset}
	if err := cfg.Validate(); err != nil {
		t.Fatalf("valid paper cross_asset config rejected: %v", err)
	}
	live := &store.FactorQuantConfig{Market: store.FactorQuantMarketCrossAsset, AllowLive: true}
	if err := live.Validate(); err == nil {
		t.Fatalf("cross_asset with AllowLive=true must be rejected")
	}
	usShort := &store.FactorQuantConfig{Market: store.FactorQuantMarketCrossAsset, USShortMode: "paper"}
	if err := usShort.Validate(); err == nil {
		t.Fatalf("cross_asset with us_short_mode must be rejected")
	}
	if err := factorQuantGuard(&AutoTraderConfig{
		Exchange:       "binance",
		StrategyConfig: &store.StrategyConfig{StrategyType: store.StrategyTypeFactorQuant, FactorQuantConfig: cfg},
	}); err == nil {
		t.Fatalf("cross_asset on binance venue must be rejected")
	}

	raw := []byte(`{"version":1,"market":"cross_asset","status":"ok","as_of":"2026-12-18","horizon":28,"weights":{"UUP":0.289}}`)
	tg, err := parseQuantTargets(raw, store.FactorQuantMarketCrossAsset)
	if err != nil || tg.Weights["UUP"] != 0.289 {
		t.Fatalf("parseQuantTargets cross_asset failed: %v", err)
	}
	// Negative weight must be blocked by fqShouldRebalance for cross_asset (long-only).
	negRaw := []byte(`{"version":1,"market":"cross_asset","status":"ok","as_of":"2026-12-18","horizon":28,"weights":{"UUP":-0.2}}`)
	negTg, err := parseQuantTargets(negRaw, store.FactorQuantMarketCrossAsset)
	if err != nil {
		t.Fatalf("unexpected parse error: %v", err)
	}
	now := time.Date(2026, 12, 19, 12, 0, 0, 0, time.UTC)
	dec := fqShouldRebalance(negTg, cfg, "", false, now)
	if dec.Rebalance || dec.Code != fqCodeShortDisabled {
		t.Fatalf("expected short_disabled on negative cross_asset weight, got %+v", dec)
	}
}

func TestFactorQuantCrossAssetPaperBroker(t *testing.T) {
	st := fqTestStore(t)
	defer st.Close()

	oldPrice := stockYahooSpotPrice
	stockYahooSpotPrice = func(_ context.Context, sym string) (float64, error) {
		switch sym {
		case "UUP":
			return 30.0, nil
		case "BTC":
			return 50000.0, nil
		default:
			return 100.0, nil
		}
	}
	t.Cleanup(func() { stockYahooSpotPrice = oldPrice })

	zero := 0.0
	fee, slip := 5.0, 3.0
	cfg := &store.FactorQuantConfig{
		Market:        store.FactorQuantMarketCrossAsset,
		LongStopPct:   &zero,
		ShortStopPct:  &zero,
		USFeeBps:      &fee,
		USSlippageBps: &slip,
	}
	at := &AutoTrader{
		id:             "ca-test-1",
		name:           "cross-asset-test",
		exchange:       "paper",
		initialBalance: 10000.0,
		store:          st,
		config: AutoTraderConfig{
			ID:             "ca-test-1",
			Exchange:       "paper",
			InitialBalance: 10000.0,
			StrategyConfig: &store.StrategyConfig{StrategyType: store.StrategyTypeFactorQuant, FactorQuantConfig: cfg},
		},
		fqNow: func() time.Time { return time.Date(2026, 12, 20, 0, 0, 0, 0, time.UTC) },
	}
	if err := factorQuantInitLedger(&at.config, st); err != nil {
		t.Fatalf("init ledger: %v", err)
	}
	if !at.IsFactorQuantUSStrategy() {
		t.Fatalf("cross_asset paper trader must expose US paper ledger reader for UI")
	}
	broker, err := at.newFactorQuantBroker()
	if err != nil {
		t.Fatalf("newFactorQuantBroker: %v", err)
	}
	qty, err := broker.FormatQty("UUP", 100.12345678, 30.0)
	if err != nil || math.Abs(qty-100.123456) > 1e-9 {
		t.Fatalf("FormatQty mismatch: qty=%v err=%v", qty, err)
	}
	buy := broker.Place(fqOrder{Symbol: "UUP", Side: fqSideLong, Kind: fqKindOpen, Qty: 10.0, Price: 30.0})
	if !buy.OK {
		t.Fatalf("buy failed: %+v", buy)
	}
	short := broker.Place(fqOrder{Symbol: "UUP", Side: fqSideShort, Kind: fqKindOpen, Qty: 1.0, Price: 30.0})
	if short.OK {
		t.Fatalf("cross_asset broker must reject short orders")
	}
	acct, err := broker.Account()
	if err != nil || len(acct.Positions) != 1 || acct.Equity <= 9990 || acct.Equity >= 10001 {
		t.Fatalf("unexpected account state: acct=%+v err=%v", acct, err)
	}
}
