package trader

import (
	"math"
	"testing"

	"nofx/trader/types"
)

type stubDecisionTrader struct {
	types.Trader
	balance   map[string]interface{}
	positions []map[string]interface{}
}

func (s *stubDecisionTrader) GetBalance() (map[string]interface{}, error) {
	return s.balance, nil
}

func (s *stubDecisionTrader) GetPositions() ([]map[string]interface{}, error) {
	return s.positions, nil
}

func TestGetAccountInfoAndPositionsTypeSafetyAndDivByZero(t *testing.T) {
	at := &AutoTrader{
		id:             "decision-safety-test",
		name:           "DecisionSafety",
		initialBalance: 1000,
		trader: &stubDecisionTrader{
			balance: map[string]interface{}{
				"totalWalletBalance":    "1200.5",
				"totalUnrealizedProfit": 50,
				"availableBalance":      nil,
				"totalEquity":           math.NaN(),
			},
			positions: []map[string]interface{}{
				// Malformed/missing/wrong-typed fields and leverage=0 must never panic or yield Inf/NaN.
				nil,
				{
					"symbol":           123,
					"side":             true,
					"entryPrice":       "bad",
					"markPrice":        struct{}{},
					"positionAmt":      nil,
					"unRealizedProfit": math.Inf(1),
					"liquidationPrice": "NaN",
					"leverage":         0.0,
				},
				// Fractional/negative/overflow leverage and string numerics must stay finite.
				{
					"symbol":           "BTCUSDT",
					"side":             "long",
					"entryPrice":       "100",
					"markPrice":        "110",
					"positionAmt":      "-2",
					"unRealizedProfit": "20",
					"liquidationPrice": "50",
					"leverage":         0.5,
				},
				{
					"symbol":           "ETHUSDT",
					"side":             "short",
					"entryPrice":       2000.0,
					"markPrice":        1900.0,
					"positionAmt":      1.0,
					"unRealizedProfit": 100.0,
					"liquidationPrice": 2500.0,
					"leverage":         -5.0,
				},
				{
					"symbol":           "SOLUSDT",
					"side":             "long",
					"entryPrice":       100.0,
					"markPrice":        100.0,
					"positionAmt":      1.0,
					"unRealizedProfit": 0.0,
					"liquidationPrice": 0.0,
					"leverage":         1e30,
				},
			},
		},
	}

	info, err := at.GetAccountInfo()
	if err != nil {
		t.Fatalf("GetAccountInfo failed: %v", err)
	}
	for _, k := range []string{"total_equity", "wallet_balance", "unrealized_profit", "margin_used", "margin_used_pct"} {
		v, ok := info[k].(float64)
		if !ok || math.IsNaN(v) || math.IsInf(v, 0) {
			t.Fatalf("GetAccountInfo[%q] invalid: %#v", k, info[k])
		}
	}
	if math.Abs(info["total_equity"].(float64)-1250.5) > 1e-9 {
		t.Fatalf("unexpected total_equity: %v", info["total_equity"])
	}
	// Expected margin (all invalid leverages fall back to 10):
	// BTC: (2*110)/10 = 22; ETH: (1*1900)/10 = 190; SOL: (1*100)/10 = 10 => 222
	if math.Abs(info["margin_used"].(float64)-222.0) > 1e-9 {
		t.Fatalf("unexpected margin_used: %v", info["margin_used"])
	}

	positions, err := at.GetPositions()
	if err != nil {
		t.Fatalf("GetPositions failed: %v", err)
	}
	if len(positions) != 5 {
		t.Fatalf("expected 5 positions, got %d", len(positions))
	}
	for i, p := range positions {
		for _, k := range []string{"entry_price", "mark_price", "quantity", "unrealized_pnl", "unrealized_pnl_pct", "liquidation_price", "margin_used"} {
			v, ok := p[k].(float64)
			if !ok || math.IsNaN(v) || math.IsInf(v, 0) {
				t.Fatalf("GetPositions[%d][%q] invalid: %#v", i, k, p[k])
			}
		}
		lev, ok := p["leverage"].(int)
		if !ok || lev <= 0 {
			t.Fatalf("GetPositions[%d][\"leverage\"] invalid: %#v", i, p["leverage"])
		}
	}
	if positions[1]["symbol"] != "" || positions[1]["side"] != "" {
		t.Fatalf("expected non-string symbol/side coerced to empty string, got %+v", positions[1])
	}
	if positions[2]["symbol"] != "BTCUSDT" || math.Abs(positions[2]["quantity"].(float64)-2.0) > 1e-9 {
		t.Fatalf("unexpected BTCUSDT position: %+v", positions[2])
	}
}
