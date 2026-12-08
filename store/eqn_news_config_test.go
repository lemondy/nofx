package store

import (
	"encoding/json"
	"strings"
	"testing"
	"time"
)

func TestCoinSourceEqnNewsDefaultsAndOmitempty(t *testing.T) {
	// Existing strategies with unset eqn_news fields must not change serialized JSON.
	plain := CoinSourceConfig{
		SourceType: "ai500",
		UseAI500:   true,
		AI500Limit: 10,
	}
	raw, err := json.Marshal(plain)
	if err != nil {
		t.Fatalf("json.Marshal(plain) failed: %v", err)
	}
	if strings.Contains(string(raw), "eqn_news") {
		t.Fatalf("expected unset eqn_news fields to be omitted, got %s", raw)
	}

	if plain.HasEqnNewsSource() {
		t.Fatal("expected HasEqnNewsSource to be false for plain ai500 config")
	}
	if got := plain.EffectiveEqnNewsChannels(); len(got) != 3 || got[0] != "oi" || got[1] != "major" || got[2] != "pricechange" {
		t.Fatalf("unexpected default channels: %v", got)
	}
	if got := plain.EffectiveEqnNewsLimit(); got != DefaultEqnNewsLimit {
		t.Fatalf("expected default limit %d, got %d", DefaultEqnNewsLimit, got)
	}
	if got := plain.EffectiveEqnNewsLookback(); got != DefaultEqnNewsLookbackMinutes*time.Minute {
		t.Fatalf("expected default lookback %dm, got %v", DefaultEqnNewsLookbackMinutes, got)
	}
	if got := plain.EffectiveEqnNewsTriggerCooldown(); got != DefaultEqnNewsTriggerCooldownSeconds*time.Second {
		t.Fatalf("expected default cooldown %ds, got %v", DefaultEqnNewsTriggerCooldownSeconds, got)
	}

	custom := CoinSourceConfig{
		SourceType:                    "mixed",
		UseEqnNews:                    true,
		EqnNewsChannels:               []string{" OI ", "unknown", "major", "oi"},
		EqnNewsLimit:                  99,
		EqnNewsLookbackMinutes:        5000,
		EqnNewsTriggerCooldownSeconds: 5,
	}
	if !custom.HasEqnNewsSource() {
		t.Fatal("expected HasEqnNewsSource to be true for mixed + UseEqnNews")
	}
	if got := custom.EffectiveEqnNewsChannels(); len(got) != 2 || got[0] != "oi" || got[1] != "major" {
		t.Fatalf("unexpected normalized channels: %v", got)
	}
	if got := custom.EffectiveEqnNewsLimit(); got != 50 {
		t.Fatalf("expected capped limit 50, got %d", got)
	}
	if got := custom.EffectiveEqnNewsLookback(); got != 24*time.Hour {
		t.Fatalf("expected capped lookback 24h, got %v", got)
	}
	if got := custom.EffectiveEqnNewsTriggerCooldown(); got != 15*time.Second {
		t.Fatalf("expected floored cooldown 15s, got %v", got)
	}

	stock := StockConfig{
		EqnNewsTriggerCooldownSeconds: 9999,
	}
	if got := stock.EffectiveEqnNewsTriggerCooldown(); got != 1800*time.Second {
		t.Fatalf("expected capped stock cooldown 1800s, got %v", got)
	}
}
