package eqnnews

import (
	"context"
	"testing"
	"time"
)

func TestExtractSignalEvents(t *testing.T) {
	now := time.Now().UTC().Format(time.RFC3339)

	// 1. Crypto pricechange with coins array
	evs := ExtractSignalEvents(NewsItem{
		No:       101,
		Time:     now,
		Channels: []string{"pricechange"},
		Source:   "Price Monitor",
		Coins:    []string{"RIVER"},
		Zh:       "币安合约监测：RIVERUSDT (RIVER) 在过去 10 秒内下跌 5.1%。",
	})
	if len(evs) != 1 || evs[0].Market != "crypto" || evs[0].Symbol != "RIVERUSDT" {
		t.Fatalf("unexpected pricechange events: %+v", evs)
	}

	// 2. Crypto major with empty coins array -> regex fallback from [EVAAUSDT]
	evs = ExtractSignalEvents(NewsItem{
		No:       102,
		Time:     now,
		Channels: []string{"major"},
		Source:   "价格巨幅波动",
		Coins:    nil,
		Zh:       "🟢 [EVAAUSDT] 币安期货价格在过去 4 小时内上涨了 52.0%",
	})
	if len(evs) != 1 || evs[0].Market != "crypto" || evs[0].Symbol != "EVAAUSDT" {
		t.Fatalf("unexpected major fallback events: %+v", evs)
	}

	// 3. US stock tfmoves with empty coins array -> ticker extraction
	evs = ExtractSignalEvents(NewsItem{
		No:       103,
		Time:     now,
		Channels: []string{"tfmoves"},
		Source:   "US Stock Big Move",
		Coins:    nil,
		Zh:       "🟢 GOOGL（Google）较昨收上涨 4.1%：$276.00 → $287.20，成交 $2.3B",
	})
	if len(evs) != 1 || evs[0].Market != "us_stock" || evs[0].Symbol != "GOOGL" {
		t.Fatalf("unexpected tfmoves events: %+v", evs)
	}

	// 4. Non-signal channel (main) is ignored
	evs = ExtractSignalEvents(NewsItem{
		No:       104,
		Time:     now,
		Channels: []string{"main"},
		Coins:    []string{"BTC"},
		Zh:       "某新闻",
	})
	if len(evs) != 0 {
		t.Fatalf("non-signal channel should produce 0 events, got %+v", evs)
	}
}

func TestSignalFeedIngestRecentAndSubscriber(t *testing.T) {
	sf := newSignalFeed()
	baseNow := time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC)
	sf.nowFn = func() time.Time { return baseNow }

	// Seed batch should populate cache without dispatching as fresh trigger events.
	var dispatched [][]SignalEvent
	sf.subscribers[1] = func(evs []SignalEvent) {
		dispatched = append(dispatched, evs)
	}

	emitted := sf.Ingest([]NewsItem{
		{
			No:       1,
			Time:     baseNow.Add(-10 * time.Minute).Format(time.RFC3339),
			Channels: []string{"oi"},
			Coins:    []string{"BTC"},
			Zh:       "BTC OI +12%",
		},
		{
			No:       2,
			Time:     baseNow.Add(-120 * time.Minute).Format(time.RFC3339),
			Channels: []string{"major"},
			Coins:    []string{"ETH"},
			Zh:       "ETH +9%",
		},
	})
	if len(emitted) != 0 {
		t.Fatalf("initial seed should not emit trigger events, got %d", len(emitted))
	}

	// Lookback 60m includes BTC (#1) and excludes ETH (#2, 120m old).
	recent := sf.Recent("crypto", []string{"oi", "major"}, 60*time.Minute, 10)
	if len(recent) != 1 || recent[0].Symbol != "BTCUSDT" {
		t.Fatalf("expected only BTCUSDT in 60m lookback, got %+v", recent)
	}

	// Subsequent unseen item (#3) should emit for trigger subscribers.
	emitted2 := sf.Ingest([]NewsItem{
		{
			No:       3,
			Time:     baseNow.Add(-1 * time.Minute).Format(time.RFC3339),
			Channels: []string{"pricechange"},
			Coins:    []string{"SOL"},
			Zh:       "SOLUSDT 10秒内上涨 5.2%",
		},
	})
	if len(emitted2) != 1 || emitted2[0].Symbol != "SOLUSDT" {
		t.Fatalf("expected SOLUSDT emitted, got %+v", emitted2)
	}

	// Query with injected fetchFn refreshes cleanly.
	sf2 := newSignalFeed()
	sf2.nowFn = func() time.Time { return baseNow }
	sf2.fetchFn = func(ctx context.Context) ([]NewsItem, error) {
		return []NewsItem{{
			No:       10,
			Time:     baseNow.Add(-5 * time.Minute).Format(time.RFC3339),
			Channels: []string{"oi"},
			Coins:    []string{"SOL"},
			Zh:       "SOL OI +18%",
		}}, nil
	}
	got, err := sf2.query(context.Background(), "crypto", []string{"oi"}, 30*time.Minute, 5)
	if err != nil || len(got) != 1 || got[0].Symbol != "SOLUSDT" {
		t.Fatalf("query refresh failed: got=%+v err=%v", got, err)
	}
}
