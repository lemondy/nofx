package trader

import (
	"testing"
	"time"

	"nofx/provider/eqnnews"
	"nofx/store"
)

func TestTriggerEqnNewsCycleCryptoCooldownAndDedup(t *testing.T) {
	now := time.Date(2026, 12, 1, 14, 0, 0, 0, time.UTC)
	at := &AutoTrader{
		id:        "crypto-1",
		name:      "CryptoTrigger",
		isRunning: true,
		config: AutoTraderConfig{
			ID:   "crypto-1",
			Name: "CryptoTrigger",
			StrategyConfig: &store.StrategyConfig{
				CoinSource: store.CoinSourceConfig{
					SourceType:                    "eqn_news",
					EqnNewsChannels:               []string{"oi", "major"},
					EqnNewsTriggerEnabled:         true,
					EqnNewsTriggerCooldownSeconds: 60,
					ExcludedCoins:                 []string{"XRPUSDT"},
				},
			},
		},
		eventNow: func() time.Time { return now },
	}

	if !at.UsesEqnNewsFeed() {
		t.Fatal("expected running eqn_news trader to report UsesEqnNewsFeed() = true")
	}

	// Non-matching channel and excluded coin should not wake up.
	if at.TriggerEqnNewsCycle([]eqnnews.SignalEvent{
		{No: 1, Market: eqnnews.MarketCrypto, Symbol: "SOLUSDT", Channels: []string{"pricechange"}},
		{No: 2, Market: eqnnews.MarketCrypto, Symbol: "XRPUSDT", Channels: []string{"oi"}},
		{No: 3, Market: eqnnews.MarketUSStock, Symbol: "NVDA", Channels: []string{"tfmoves"}},
	}) {
		t.Fatal("expected non-matching channel / excluded coin / stock event not to trigger crypto trader")
	}

	// Matching OI event wakes up.
	if !at.TriggerEqnNewsCycle([]eqnnews.SignalEvent{
		{No: 4, Market: eqnnews.MarketCrypto, Symbol: "ETHUSDT", Channels: []string{"oi"}},
	}) {
		t.Fatal("expected matching crypto oi event to enqueue wakeup")
	}

	select {
	case sig := <-at.ensureEventTriggerCh():
		if sig.Reason == "" {
			t.Fatal("expected non-empty wakeup reason")
		}
	default:
		t.Fatal("expected signal on eventTriggerCh")
	}

	// Cooldown prevents triggering new symbol within 60s.
	now = now.Add(30 * time.Second)
	if at.TriggerEqnNewsCycle([]eqnnews.SignalEvent{
		{No: 5, Market: eqnnews.MarketCrypto, Symbol: "BTCUSDT", Channels: []string{"major"}},
	}) {
		t.Fatal("expected trader cooldown (30s < 60s) to block BTCUSDT wakeup")
	}

	// Past cooldown (70s), same symbol ETHUSDT is still deduped within 15m.
	now = now.Add(40 * time.Second)
	if at.TriggerEqnNewsCycle([]eqnnews.SignalEvent{
		{No: 6, Market: eqnnews.MarketCrypto, Symbol: "ETHUSDT", Channels: []string{"oi"}},
	}) {
		t.Fatal("expected per-symbol 15m dedup to skip repeated ETHUSDT signal")
	}

	// Different symbol BTCUSDT wakes up once past cooldown.
	if !at.TriggerEqnNewsCycle([]eqnnews.SignalEvent{
		{No: 7, Market: eqnnews.MarketCrypto, Symbol: "BTCUSDT", Channels: []string{"major"}},
	}) {
		t.Fatal("expected distinct BTCUSDT signal past cooldown to wake trader")
	}
	<-at.ensureEventTriggerCh()

	// Past 15m dedup window, ETHUSDT can trigger again.
	now = now.Add(16 * time.Minute)
	if !at.TriggerEqnNewsCycle([]eqnnews.SignalEvent{
		{No: 8, Market: eqnnews.MarketCrypto, Symbol: "ETHUSDT", Channels: []string{"oi"}},
	}) {
		t.Fatal("expected ETHUSDT to re-trigger after 15m dedup window")
	}
}

func TestTriggerEqnNewsCycleUSStockSessionAndWatchlist(t *testing.T) {
	loc, err := time.LoadLocation("America/New_York")
	if err != nil {
		t.Fatalf("LoadLocation failed: %v", err)
	}
	// Tuesday 2026-12-01 22:00 ET -> closed session
	now := time.Date(2026, 12, 1, 22, 0, 0, 0, loc)

	at := &AutoTrader{
		id:        "stock-1",
		name:      "StockTrigger",
		isRunning: true,
		config: AutoTraderConfig{
			ID:   "stock-1",
			Name: "StockTrigger",
			StrategyConfig: &store.StrategyConfig{
				StrategyType: store.StrategyTypeUSStock,
				StockConfig: &store.StockConfig{
					Symbols:                       []string{"NVDAUS", "NVDABUSDT", "AAPLBUSDT"},
					SymbolSource:                  store.StockSymbolSourceManual,
					EqnNewsTriggerEnabled:         true,
					EqnNewsTriggerCooldownSeconds: 60,
				},
			},
		},
		eventNow: func() time.Time { return now },
	}
	at.config.StrategyConfig.StockConfig.Symbols = []string{"NVDABUSDT", "AAPLBUSDT"}

	if !at.UsesEqnNewsFeed() {
		t.Fatal("expected enabled us_stock trigger trader to report UsesEqnNewsFeed() = true")
	}

	// Closed session -> skip.
	if at.TriggerEqnNewsCycle([]eqnnews.SignalEvent{
		{No: 10, Market: eqnnews.MarketUSStock, Symbol: "NVDA", Channels: []string{"tfmoves"}},
	}) {
		t.Fatal("expected closed US session not to trigger stock trader")
	}

	// Regular session 10:30 ET -> TSLA not in watchlist, NVDA is in watchlist.
	now = time.Date(2026, 12, 1, 10, 30, 0, 0, loc)
	if at.TriggerEqnNewsCycle([]eqnnews.SignalEvent{
		{No: 11, Market: eqnnews.MarketUSStock, Symbol: "TSLA", Channels: []string{"tfmoves"}},
	}) {
		t.Fatal("expected non-watchlist TSLA not to trigger manual stock trader")
	}

	if !at.TriggerEqnNewsCycle([]eqnnews.SignalEvent{
		{No: 12, Market: eqnnews.MarketUSStock, Symbol: "NVDA", Channels: []string{"tfmoves"}},
	}) {
		t.Fatal("expected NVDA -> NVDABUSDT in open session to trigger stock trader")
	}
	<-at.ensureEventTriggerCh()
}

func TestTriggerEqnNewsCycleGuards(t *testing.T) {
	now := time.Date(2026, 12, 1, 14, 0, 0, 0, time.UTC)
	events := []eqnnews.SignalEvent{
		{No: 20, Market: eqnnews.MarketCrypto, Symbol: "BTCUSDT", Channels: []string{"oi"}},
	}

	fq := &AutoTrader{
		id:        "fq-1",
		isRunning: true,
		config: AutoTraderConfig{
			StrategyConfig: &store.StrategyConfig{
				StrategyType:      store.StrategyTypeFactorQuant,
				FactorQuantConfig: &store.FactorQuantConfig{},
				CoinSource: store.CoinSourceConfig{
					SourceType:            "eqn_news",
					EqnNewsTriggerEnabled: true,
				},
			},
		},
		eventNow: func() time.Time { return now },
	}
	if fq.UsesEqnNewsFeed() || fq.TriggerEqnNewsCycle(events) {
		t.Fatal("factor_quant trader must never use EquationNews event trigger")
	}

	grid := &AutoTrader{
		id:        "grid-1",
		isRunning: true,
		config: AutoTraderConfig{
			StrategyConfig: &store.StrategyConfig{
				StrategyType: "grid_trading",
				CoinSource: store.CoinSourceConfig{
					SourceType:            "eqn_news",
					EqnNewsTriggerEnabled: true,
				},
			},
		},
		eventNow: func() time.Time { return now },
	}
	if grid.UsesEqnNewsFeed() || grid.TriggerEqnNewsCycle(events) {
		t.Fatal("grid_trading trader must never use EquationNews event trigger")
	}
}
