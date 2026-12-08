package kernel

import (
	"math"
	"reflect"
	"testing"

	"nofx/market/breakout"
	"nofx/store"
)

func TestSortMixedCandidatesByConfluenceScoreAndSymbol(t *testing.T) {
	t.Run("multi-source beats single-source regardless of score", func(t *testing.T) {
		in := []CandidateCoin{
			{Symbol: "AUSDT", Sources: []string{"short_scan"}, ShortScore: 99},
			{Symbol: "ZUSDT", Sources: []string{"ai500", "oi_top"}},
			{Symbol: "MUSDT", Sources: []string{"short_scan", "piggy_dash"}, ShortScore: 70, PiggyDashScore: 85},
			{Symbol: "BUSDT", Sources: []string{"ai500", "piggy_dash"}, PiggyDashScore: 80},
		}
		sortMixedCandidates(in)
		got := []string{in[0].Symbol, in[1].Symbol, in[2].Symbol, in[3].Symbol}
		want := []string{"MUSDT", "BUSDT", "ZUSDT", "AUSDT"}
		if !reflect.DeepEqual(got, want) {
			t.Fatalf("order=%v want %v", got, want)
		}
	})

	t.Run("single-source ranks by scanner conviction score descending", func(t *testing.T) {
		in := []CandidateCoin{
			{Symbol: "AUSDT", Sources: []string{"short_scan"}, ShortScore: 55},
			{Symbol: "ZUSDT", Sources: []string{"short_scan"}, ShortScore: 92},
			{Symbol: "MUSDT", Sources: []string{"piggy_dash"}, PiggyDashScore: 78},
			{Symbol: "BUSDT", Sources: []string{"ai500"}},
		}
		sortMixedCandidates(in)
		got := []string{in[0].Symbol, in[1].Symbol, in[2].Symbol, in[3].Symbol}
		want := []string{"ZUSDT", "MUSDT", "AUSDT", "BUSDT"}
		if !reflect.DeepEqual(got, want) {
			t.Fatalf("order=%v want %v", got, want)
		}
	})

	t.Run("equal zero negative and non-finite scores fall back to alphabetical", func(t *testing.T) {
		in := []CandidateCoin{
			{Symbol: "ZUSDT", Sources: []string{"short_scan"}, ShortScore: -10},
			{Symbol: "DUSDT", Sources: []string{"piggy_dash"}, PiggyDashScore: math.NaN()},
			{Symbol: "CUSDT", Sources: []string{"short_scan"}, ShortScore: math.Inf(1)},
			{Symbol: "BUSDT", Sources: []string{"piggy_dash"}, PiggyDashScore: math.Inf(-1)},
			{Symbol: "AUSDT", Sources: []string{"ai500"}, ShortScore: 0},
			{Symbol: "YUSDT", Sources: []string{"short_scan"}, ShortScore: 80.0},
			{Symbol: "XUSDT", Sources: []string{"piggy_dash"}, PiggyDashScore: 80.0 + 1e-12},
		}
		sortMixedCandidates(in)
		got := make([]string, len(in))
		for i, c := range in {
			got[i] = c.Symbol
		}
		want := []string{"XUSDT", "YUSDT", "AUSDT", "BUSDT", "CUSDT", "DUSDT", "ZUSDT"}
		if !reflect.DeepEqual(got, want) {
			t.Fatalf("order=%v want %v", got, want)
		}
	})
}

func TestPiggyDashScorePopulatedStandaloneAndMixed(t *testing.T) {
	s := breakout.DefaultScheduler()
	t.Cleanup(func() { s.SetSnapshotForTest(nil) })
	s.SetSnapshotForTest([]breakout.ScanResult{
		{Symbol: "AAAUSDT", Direction: breakout.DirUp, Score: 64.5, Grade: "medium", Pattern: breakout.PatternBreakout},
		{Symbol: "ZZZUSDT", Direction: breakout.DirDown, Score: 88.25, Grade: "strong", Pattern: breakout.PatternRetestHold},
	})

	standalone := NewStrategyEngine(&store.StrategyConfig{CoinSource: store.CoinSourceConfig{
		SourceType:     "piggy_dash",
		PiggyDashLimit: 5,
	}})
	coins, err := standalone.GetCandidateCoins()
	if err != nil {
		t.Fatalf("standalone GetCandidateCoins: %v", err)
	}
	bySym := map[string]CandidateCoin{}
	for _, c := range coins {
		bySym[c.Symbol] = c
	}
	if bySym["AAAUSDT"].PiggyDashScore != 64.5 || bySym["ZZZUSDT"].PiggyDashScore != 88.25 {
		t.Fatalf("standalone PiggyDashScore not populated: %+v", coins)
	}

	mixed := NewStrategyEngine(&store.StrategyConfig{CoinSource: store.CoinSourceConfig{
		SourceType:     "mixed",
		UsePiggyDash:   true,
		PiggyDashLimit: 5,
	}})
	mixedCoins, err := mixed.GetCandidateCoins()
	if err != nil {
		t.Fatalf("mixed GetCandidateCoins: %v", err)
	}
	if len(mixedCoins) != 2 {
		t.Fatalf("expected 2 mixed candidates, got %+v", mixedCoins)
	}
	if mixedCoins[0].Symbol != "ZZZUSDT" || mixedCoins[0].PiggyDashScore != 88.25 {
		t.Fatalf("expected ZZZUSDT (score 88.25) ranked first in mixed pool, got %+v", mixedCoins)
	}
	if mixedCoins[1].Symbol != "AAAUSDT" || mixedCoins[1].PiggyDashScore != 64.5 {
		t.Fatalf("expected AAAUSDT (score 64.5) ranked second in mixed pool, got %+v", mixedCoins)
	}
}
