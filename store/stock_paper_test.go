package store

import (
	"math"
	"testing"
	"time"
)

func TestStockPaperLedgerRoundTrip(t *testing.T) {
	st := newTestStore(t)
	sp := st.StockPaper()
	now := time.Now()
	acct, err := sp.EnsureAccount("tr", 0)
	if err != nil || acct.Cash != DefaultStockPaperCash {
		t.Fatalf("default account %+v %v", acct, err)
	}
	if again, _ := sp.EnsureAccount("tr", 777); again.Cash != DefaultStockPaperCash {
		t.Fatal("EnsureAccount must not reset an existing ledger")
	}
	if _, err := sp.OpenOrAdd("tr", "AAPLBUSDT", 10, 100, 95, 120, now); err != nil {
		t.Fatal(err)
	}
	pos, err := sp.OpenOrAdd("tr", "AAPLBUSDT", 10, 110, 100, 0, now)
	if err != nil || math.Abs(pos.AvgPrice-105) > 1e-9 || pos.Quantity != 20 || pos.InitialStop != 95 || pos.Stop != 100 || pos.TakeProfit != 0 {
		t.Fatalf("merged position %+v %v", pos, err)
	}
	pnl, closed, err := sp.Reduce("tr", "AAPLBUSDT", 5, 115, now, "ai_reduce")
	if err != nil || closed || math.Abs(pnl-50) > 1e-9 {
		t.Fatalf("partial reduce pnl=%v closed=%v err=%v", pnl, closed, err)
	}
	pnl, closed, err = sp.Reduce("tr", "AAPLBUSDT", 0, 125, now, "ai_close")
	if err != nil || !closed || math.Abs(pnl-15*20) > 1e-9 {
		t.Fatalf("full close pnl=%v closed=%v err=%v", pnl, closed, err)
	}
	rows, _ := sp.ListClosed("tr", 10)
	if len(rows) != 1 || rows[0].Status != StockPaperClosed || math.Abs(rows[0].RealizedPnL-350) > 1e-9 || math.Abs(rows[0].ExitPrice-(5*115+15*125)/20.0) > 1e-9 {
		t.Fatalf("closed row %+v", rows)
	}
	if open, _ := sp.ListOpen("tr"); len(open) != 0 {
		t.Fatal("no open rows expected")
	}
	acct, _ = sp.GetAccount("tr")
	if math.Abs(acct.Cash-(10000+350)) > 1e-9 {
		t.Fatalf("cash %v", acct.Cash)
	}
}

func TestApplyExternalReductionKeepsCostBase(t *testing.T) {
	st := newTestStore(t)
	row := &TraderPosition{TraderID: "tr", Symbol: "AAPLBUSDT", Side: "LONG", Quantity: 10, EntryQuantity: 10, EntryPrice: 100, EntryTime: 1, AIManaged: true, Status: "OPEN"}
	if err := st.Position().CreateOpenPosition(row); err != nil {
		t.Fatal(err)
	}
	if err := st.Position().ApplyExternalReduction(row.ID, 6, 101, time.Now()); err != nil {
		t.Fatal(err)
	}
	rows, _ := st.Position().StockOwnedRows("tr", "AAPLBUSDT")
	if len(rows) != 1 || rows[0].Quantity != 6 || rows[0].EntryQuantity != 6 || rows[0].RealizedPnL != 0 {
		t.Fatalf("after shrink %+v", rows)
	}
	if err := st.Position().ApplyExternalReduction(row.ID, 0, 101, time.Now()); err != nil {
		t.Fatal(err)
	}
	if rows, _ = st.Position().StockOwnedRows("tr", "AAPLBUSDT"); len(rows) != 0 {
		t.Fatal("row should be closed")
	}
	closed, _ := st.Position().GetClosedPositions("tr", 5)
	if len(closed) != 1 || closed[0].CloseReason != "external" || closed[0].RealizedPnL != 0 {
		t.Fatalf("closed %+v", closed)
	}
}

func TestStockBookEntryFillIsAtomicAndIdempotent(t *testing.T) {
	st := newTestStore(t)
	sp := st.StockPaper()
	fill := func(qty, price float64) *TraderPosition {
		return &TraderPosition{TraderID: "tr", Symbol: "AAPLBUSDT", Side: "LONG", Quantity: qty, EntryQuantity: qty, EntryPrice: price,
			EntryTime: 1, Leverage: 1, Status: "OPEN", Source: "system", AIManaged: true, InitialStopLoss: 90}
	}
	pend := func(filled float64) *StockPendingEntry {
		return &StockPendingEntry{TraderID: "tr", Symbol: "AAPLBUSDT", OrderID: "9", Quantity: 4, FilledQty: filled, FilledQuote: filled * 100}
	}
	booked, err := sp.BookEntryFill(fill(2, 100), pend(2), true)
	if err != nil || !booked {
		t.Fatalf("first fill booked=%v err=%v", booked, err)
	}
	// Replaying the same watermark books nothing (restart / double delivery).
	booked, err = sp.BookEntryFill(fill(2, 100), pend(2), true)
	if err != nil || booked {
		t.Fatalf("replay booked=%v err=%v", booked, err)
	}
	rows, _ := st.Position().StockOwnedRows("tr", "AAPLBUSDT")
	if len(rows) != 1 || rows[0].Quantity != 2 {
		t.Fatalf("replay changed the position: %+v", rows)
	}
	// A failing watermark write rolls the position increment back.
	if err := st.GormDB().Exec(`CREATE TRIGGER fail_wm BEFORE UPDATE ON stock_pending_entries BEGIN SELECT RAISE(ABORT, 'injected'); END`).Error; err != nil {
		t.Fatal(err)
	}
	if _, err := sp.BookEntryFill(fill(2, 80), pend(4), true); err == nil {
		t.Fatal("expected injected failure")
	}
	rows, _ = st.Position().StockOwnedRows("tr", "AAPLBUSDT")
	if len(rows) != 1 || rows[0].Quantity != 2 {
		t.Fatalf("position increment escaped the failed transaction: %+v", rows)
	}
	pending, _ := sp.ListPending("tr")
	if len(pending) != 1 || pending[0].FilledQty != 2 || pending[0].FilledQuote != 200 {
		t.Fatalf("watermark moved despite the rollback: %+v", pending)
	}
	st.GormDB().Exec(`DROP TRIGGER fail_wm`)
	if booked, err := sp.BookEntryFill(fill(2, 80), pend(4), false); err != nil || !booked {
		t.Fatalf("retry booked=%v err=%v", booked, err)
	}
	rows, _ = st.Position().StockOwnedRows("tr", "AAPLBUSDT")
	if len(rows) != 1 || rows[0].Quantity != 4 {
		t.Fatalf("after retry: %+v", rows)
	}
	if in, _ := sp.ListProtectionIntents("tr"); !in["AAPLBUSDT"] {
		t.Fatalf("intent not recorded with the fill: %v", in)
	}
}

func TestStockWeekHaltPersistsPerTraderAndMode(t *testing.T) {
	st := newTestStore(t)
	sp := st.StockPaper()
	if h, err := sp.GetWeekHalt("tr", "live"); err != nil || h != nil {
		t.Fatalf("empty: %+v %v", h, err)
	}
	now := time.Date(2026, 10, 21, 15, 0, 0, 0, time.UTC)
	if err := sp.SetWeekHalt("tr", "live", "2026-10-19", 100, now); err != nil {
		t.Fatal(err)
	}
	h, err := sp.GetWeekHalt("tr", "live")
	if err != nil || h == nil || h.WeekKey != "2026-10-19" || h.StartEquity != 100 {
		t.Fatalf("round trip: %+v %v", h, err)
	}
	if p, _ := sp.GetWeekHalt("tr", "paper"); p != nil {
		t.Fatalf("paper must not inherit the live circuit: %+v", p)
	}
	if o, _ := sp.GetWeekHalt("other", "live"); o != nil {
		t.Fatalf("other trader must be untouched: %+v", o)
	}
	// Replace within the same key (upsert), then clear.
	if err := sp.SetWeekHalt("tr", "live", "2026-10-26", 90, now); err != nil {
		t.Fatal(err)
	}
	if h, _ := sp.GetWeekHalt("tr", "live"); h == nil || h.WeekKey != "2026-10-26" || h.StartEquity != 90 {
		t.Fatalf("upsert: %+v", h)
	}
	if err := sp.ClearWeekHalt("tr", "live"); err != nil {
		t.Fatal(err)
	}
	if h, _ := sp.GetWeekHalt("tr", "live"); h != nil {
		t.Fatalf("after clear: %+v", h)
	}
}

func TestStockPaperFeeHooks(t *testing.T) {
	st := newTestStore(t)
	sp := st.StockPaper()
	now := time.Now()
	if _, err := sp.EnsureAccount("fee", 10000); err != nil {
		t.Fatal(err)
	}
	pos, fee, err := sp.OpenOrAddWithFee("fee", "AAPLBUSDT", 10, 100, 0, 0, 10, now) // 10 bps of 1000
	if err != nil || math.Abs(fee-1) > 1e-9 || math.Abs(pos.Fee-1) > 1e-9 {
		t.Fatalf("open fee %v pos=%+v err=%v", fee, pos, err)
	}
	acct, _ := sp.GetAccount("fee")
	if math.Abs(acct.Cash-(10000-1000-1)) > 1e-9 {
		t.Fatalf("cash after buy %v", acct.Cash)
	}
	if _, fee, err = sp.OpenOrAddWithFee("fee", "AAPLBUSDT", 10, 110, 0, 0, 10, now); err != nil || math.Abs(fee-1.1) > 1e-9 {
		t.Fatalf("add fee %v %v", fee, err)
	}
	pnl, closed, fee, err := sp.ReduceWithFee("fee", "AAPLBUSDT", 0, 120, 10, now, "x") // sells all 20 @120 = 2400
	if err != nil || !closed || math.Abs(fee-2.4) > 1e-9 || math.Abs(pnl-(120-105)*20) > 1e-9 {
		t.Fatalf("sell pnl=%v closed=%v fee=%v err=%v", pnl, closed, fee, err)
	}
	acct, _ = sp.GetAccount("fee")
	want := 10000 - 1000 - 1 - 1100 - 1.1 + 2400 - 2.4
	if math.Abs(acct.Cash-want) > 1e-9 {
		t.Fatalf("cash %v want %v", acct.Cash, want)
	}
	closedRows, _ := sp.ListClosed("fee", 5)
	if len(closedRows) != 1 || math.Abs(closedRows[0].Fee-(1+1.1+2.4)) > 1e-9 {
		t.Fatalf("closed rows %+v", closedRows)
	}
	// The legacy entry points stay fee-free.
	if _, err := sp.OpenOrAdd("fee", "MSFTBUSDT", 1, 100, 0, 0, now); err != nil {
		t.Fatal(err)
	}
	if rows, _ := sp.ListOpen("fee"); len(rows) != 1 || rows[0].Fee != 0 {
		t.Fatalf("legacy OpenOrAdd charged a fee: %+v", rows)
	}
}

func TestStockPaperSetProtectionSide(t *testing.T) {
	st := newTestStore(t)
	sp := st.StockPaper()
	now := time.Now()
	if _, err := sp.EnsureAccount("prot", 10000); err != nil {
		t.Fatal(err)
	}
	if _, _, err := sp.OpenOrAddWithFee("prot", "AAPLBUSDT", 5, 100, 0, 0, 0, now); err != nil {
		t.Fatal(err)
	}
	// Wrong side must not touch the LONG row.
	if err := sp.SetProtectionSide("prot", "AAPLBUSDT", StockPaperShort, 120, 0, now); err != nil {
		t.Fatal(err)
	}
	rows, _ := sp.ListOpen("prot")
	if len(rows) != 1 || rows[0].Stop != 0 || rows[0].InitialStop != 0 {
		t.Fatalf("wrong-side write mutated position: %+v", rows)
	}
	// First write stamps both Stop and write-once InitialStop.
	if err := sp.SetProtectionSide("prot", "AAPLBUSDT", StockPaperLong, 80, 0, now); err != nil {
		t.Fatal(err)
	}
	rows, _ = sp.ListOpen("prot")
	if rows[0].Stop != 80 || rows[0].InitialStop != 80 {
		t.Fatalf("first SetProtectionSide = (stop=%v init=%v), want (80, 80)", rows[0].Stop, rows[0].InitialStop)
	}
	// Subsequent updates move Stop while keeping InitialStop anchored.
	if err := sp.SetProtectionSide("prot", "AAPLBUSDT", StockPaperLong, 92, 0, now); err != nil {
		t.Fatal(err)
	}
	rows, _ = sp.ListOpen("prot")
	if rows[0].Stop != 92 || rows[0].InitialStop != 80 {
		t.Fatalf("second SetProtectionSide = (stop=%v init=%v), want (92, 80)", rows[0].Stop, rows[0].InitialStop)
	}
	// Disabling clears Stop to 0 while keeping InitialStop.
	if err := sp.SetProtectionSide("prot", "AAPLBUSDT", StockPaperLong, 0, 0, now); err != nil {
		t.Fatal(err)
	}
	rows, _ = sp.ListOpen("prot")
	if rows[0].Stop != 0 || rows[0].InitialStop != 80 {
		t.Fatalf("clear SetProtectionSide = (stop=%v init=%v), want (0, 80)", rows[0].Stop, rows[0].InitialStop)
	}
	// Short position works identically.
	if _, _, err := sp.OpenOrAddSideWithFee("prot", "MSFTBUSDT", StockPaperShort, 2, 200, 0, 0, 0, now); err != nil {
		t.Fatal(err)
	}
	if err := sp.SetProtectionSide("prot", "MSFTBUSDT", StockPaperShort, 240, 0, now); err != nil {
		t.Fatal(err)
	}
	rows, _ = sp.ListOpen("prot")
	var msft *StockPaperPosition
	for _, r := range rows {
		if r.Symbol == "MSFTBUSDT" {
			msft = r
		}
	}
	if msft == nil || msft.Stop != 240 || msft.InitialStop != 240 {
		t.Fatalf("short SetProtectionSide = %+v, want (240, 240)", msft)
	}
}
