package kernel

import (
	"context"
	"strings"
	"testing"
	"time"

	"nofx/provider/eqnnews"
	"nofx/store"
)

func TestGetCandidateCoinsEqnNewsStandaloneAndMixed(t *testing.T) {
	origQuery := queryEqnNewsSignalsFn
	t.Cleanup(func() { queryEqnNewsSignalsFn = origQuery })

	queryEqnNewsSignalsFn = func(ctx context.Context, marketName string, channels []string, lookback time.Duration, limit int) ([]eqnnews.SignalEvent, error) {
		if marketName != eqnnews.MarketCrypto {
			t.Fatalf("expected crypto market, got %q", marketName)
		}
		return []eqnnews.SignalEvent{
			{No: 103, Market: eqnnews.MarketCrypto, Symbol: "SOLUSDT", Channels: []string{"oi"}, Headline: "OI jumped +18% in 5m"},
			{No: 102, Market: eqnnews.MarketCrypto, Symbol: "BTCUSDT", Channels: []string{"major"}, Headline: "Major breakout alert"},
			{No: 101, Market: eqnnews.MarketCrypto, Symbol: "SOLUSDT", Channels: []string{"pricechange"}, Headline: "Price +4.2% in 10m"},
		}, nil
	}

	eng := NewStrategyEngine(&store.StrategyConfig{
		CoinSource: store.CoinSourceConfig{
			SourceType:             "eqn_news",
			EqnNewsChannels:        []string{"oi", "major", "pricechange"},
			EqnNewsLimit:           5,
			EqnNewsLookbackMinutes: 120,
			ExcludedCoins:          []string{"BTCUSDT"},
		},
	})

	coins, err := eng.GetCandidateCoins()
	if err != nil {
		t.Fatalf("GetCandidateCoins(eqn_news) failed: %v", err)
	}
	if len(coins) != 1 {
		t.Fatalf("expected 1 candidate after BTCUSDT exclusion, got %d (%+v)", len(coins), coins)
	}
	if coins[0].Symbol != "SOLUSDT" {
		t.Fatalf("expected SOLUSDT, got %s", coins[0].Symbol)
	}
	if len(coins[0].EqnNewsSignals) != 2 {
		t.Fatalf("expected 2 merged signal summaries for SOLUSDT, got %v", coins[0].EqnNewsSignals)
	}

	// Verify mixed mode merges static + eqn_news and keeps EqnNewsSignals attached.
	useStatic := true
	mixedEng := NewStrategyEngine(&store.StrategyConfig{
		CoinSource: store.CoinSourceConfig{
			SourceType:      "mixed",
			UseStatic:       &useStatic,
			StaticCoins:     []string{"BTCUSDT", "ETHUSDT"},
			UseEqnNews:      true,
			EqnNewsChannels: []string{"oi", "major"},
			EqnNewsLimit:    5,
		},
	})
	mixed, err := mixedEng.GetCandidateCoins()
	if err != nil {
		t.Fatalf("GetCandidateCoins(mixed) failed: %v", err)
	}
	var btc, sol *CandidateCoin
	for i := range mixed {
		switch mixed[i].Symbol {
		case "BTCUSDT":
			btc = &mixed[i]
		case "SOLUSDT":
			sol = &mixed[i]
		}
	}
	if btc == nil || len(btc.Sources) != 2 {
		t.Fatalf("expected BTCUSDT with 2 sources (static+eqn_news), got %+v", btc)
	}
	if len(btc.EqnNewsSignals) != 1 || !strings.Contains(btc.EqnNewsSignals[0], "Major breakout alert") {
		t.Fatalf("expected BTCUSDT EqnNewsSignals preserved in mixed merge, got %+v", btc)
	}
	if sol == nil || IsPureShortScanCandidate(sol) {
		t.Fatalf("expected SOLUSDT present and not pure-short-scan, got %+v", sol)
	}

	if got := eng.formatCoinSourceTag([]string{"eqn_news"}); !strings.Contains(got, "EquationNews") {
		t.Fatalf("expected formatCoinSourceTag for eqn_news, got %q", got)
	}
}
