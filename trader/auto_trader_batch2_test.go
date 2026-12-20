package trader

import (
	"strings"
	"testing"

	"nofx/kernel"
	"nofx/store"
	"nofx/trader/types"
)

type malformedPosMock struct {
	Trader
	positions []map[string]interface{}
}

func (m *malformedPosMock) GetBalance() (map[string]interface{}, error) {
	return map[string]interface{}{
		"totalWalletBalance":    1000.0,
		"totalUnrealizedProfit": 0.0,
		"availableBalance":      1000.0,
		"totalEquity":           1000.0,
	}, nil
}

func (m *malformedPosMock) GetPositions() ([]map[string]interface{}, error) {
	return m.positions, nil
}

func (m *malformedPosMock) GetOpenOrders(symbol string) ([]types.OpenOrder, error) {
	return nil, nil
}

func TestIndodaxRejectedByNewAutoTrader(t *testing.T) {
	_, err := NewAutoTrader(AutoTraderConfig{
		ID:             "indodax-test",
		Name:           "Indodax Test",
		Exchange:       "indodax",
		InitialBalance: 1000,
		StrategyConfig: &store.StrategyConfig{
			StrategyType: "ai_trading",
		},
	}, nil, "user-1")
	if err == nil {
		t.Fatal("expected NewAutoTrader to reject indodax")
	}
	if !strings.Contains(strings.ToLower(err.Error()), "indodax") {
		t.Fatalf("expected indodax error message, got: %v", err)
	}
}

func TestBuildAccountContextSkipsMalformedPositionsWithoutPanic(t *testing.T) {
	at := riskTestTrader(store.RiskControlConfig{})
	at.name = "malformed-pos-test"
	at.initialBalance = 1000
	at.strategyEngine = kernel.NewStrategyEngine(&store.StrategyConfig{})
	at.trader = &malformedPosMock{
		positions: []map[string]interface{}{
			{"symbol": 123, "side": "long", "positionAmt": 1.0},
			{"symbol": "ETHUSDT", "side": nil, "positionAmt": 1.0},
			{"symbol": "SOLUSDT", "side": "long", "positionAmt": "bad"},
			{
				"symbol":           "BTCUSDT",
				"side":             "long",
				"positionAmt":      0.5,
				"entryPrice":       "bad",
				"markPrice":        nil,
				"unRealizedProfit": "bad",
				"liquidationPrice": "bad",
			},
		},
	}

	ctx, err := at.buildAccountContext()
	if err != nil {
		t.Fatalf("buildAccountContext failed: %v", err)
	}
	if len(ctx.Positions) != 1 || ctx.Positions[0].Symbol != "BTCUSDT" {
		t.Fatalf("expected only BTCUSDT position to remain, got %+v", ctx.Positions)
	}
	if ctx.Positions[0].EntryPrice != 0 || ctx.Positions[0].MarkPrice != 0 || ctx.Positions[0].UnrealizedPnL != 0 || ctx.Positions[0].LiquidationPrice != 0 {
		t.Fatalf("expected malformed numeric fields to default to 0, got %+v", ctx.Positions[0])
	}
}
