package manager

import (
	"testing"

	"nofx/provider/eqnnews"
	"nofx/trader"
)

func TestTraderManagerEqnNewsConsumersAndNotify(t *testing.T) {
	tm := NewTraderManager()
	if tm.HasEqnNewsConsumers() {
		t.Fatal("expected empty TraderManager to have no eqn_news consumers")
	}

	// Nil/empty slice notify must safely return 0.
	tm.traders["nil-entry"] = nil
	tm.traders["zero-trader"] = &trader.AutoTrader{}
	if tm.HasEqnNewsConsumers() {
		t.Fatal("expected stopped/empty AutoTrader not to count as consumer")
	}
	if got := tm.NotifyEqnNewsSignals([]eqnnews.SignalEvent{{No: 1, Market: eqnnews.MarketCrypto, Symbol: "BTCUSDT", Channels: []string{"oi"}}}); got != 0 {
		t.Fatalf("expected 0 notifications for idle traders, got %d", got)
	}
}
