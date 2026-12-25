package trader

import (
	"context"
	"errors"
	"fmt"
	"math"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"

	"nofx/logger"
	"nofx/market/usstock"
	"nofx/store"
	"nofx/trader/binance"
	"nofx/trader/paper"
	"nofx/trader/types"
)

// factor_quant (design 2026-11-01): execution. A broker hides the venue:
// crypto drives either the paper futures simulator or (when explicitly opted in
// via allow_live) live Binance Futures; US books the bStock paper ledger only.

// fqAccount is the account state a rebalance plans against.
type fqAccount struct {
	Equity     float64
	Balance    float64 // wallet / cash
	Unrealized float64
	Exposure   float64 // Σ |notional|
	Positions  []fqPosition
}

// fqResult is the outcome of one planned order.
type fqResult struct {
	Order      fqOrder
	OK         bool
	Err        string
	FillQty    float64
	FillPrice  float64
	OrderID    string
	Fee        float64 // trading fee paid (USDT), paper-ledger fills
	StopPrice  float64 // stop level checked after the order (0 = none)
	StopExited bool    // protection closed an already breached position at market
	StopErr    string
	Uncertain  bool    // true when exchange returned SubmitUnknown (exposure stays reserved until reconciled)
	Note       string
}

// failed reports whether the order or its protection did not complete.
func (r fqResult) failed() bool { return !r.OK || r.StopErr != "" }

// fqBroker is the venue seam.
type fqBroker interface {
	Account() (*fqAccount, error)
	Price(symbol string) (float64, error)
	// FormatQty rounds to the venue lot; 0 means below the venue minimum.
	FormatQty(symbol string, qty, price float64) (float64, error)
	Place(o fqOrder) fqResult
}

// ------------------------------------------------------------ crypto: paper futures

// fqFuturesTrader is the slice of types.Trader the crypto broker needs, so
// tests can substitute a fake.
type fqFuturesTrader interface {
	GetBalance() (map[string]interface{}, error)
	GetPositions() ([]map[string]interface{}, error)
	OpenLong(symbol string, quantity float64, leverage int) (map[string]interface{}, error)
	OpenShort(symbol string, quantity float64, leverage int) (map[string]interface{}, error)
	CloseLong(symbol string, quantity float64) (map[string]interface{}, error)
	CloseShort(symbol string, quantity float64) (map[string]interface{}, error)
	SetLeverage(symbol string, leverage int) error
	GetMarketPrice(symbol string) (float64, error)
	SetStopLoss(symbol string, positionSide string, quantity, stopPrice float64) error
	CancelStopLossOrdersForSide(symbol, positionSide string) error
	FormatQuantity(symbol string, quantity float64) (string, error)
}

// fqPostFillPositionRetryDelay waits once for live exchange read-after-write
// propagation if GetPositions immediately after a market open has not yet
// reflected the fill (test seam).
var fqPostFillPositionRetryDelay = 300 * time.Millisecond

type fqFuturesBroker struct {
	t             fqFuturesTrader
	at            *AutoTrader // optional: supplies FactorQuantConfig & shared peak watermarks
	live          bool        // true for live Binance Futures; false for paper simulator
	isCrossMargin bool        // live Binance Futures margin mode (enforced via SetMarginMode)
	leverage      int
	longStopPct   float64 // 0 = no stop
	shortStopPct  float64 // 0 = no stop
	marginSet     map[string]bool
	levSet        map[string]bool
	stops         map[string]float64
	peaks         map[string]float64 // sym:side -> favorable peak mark
	entries       map[string]float64 // sym:side -> last seen entry price
}

func newFQFuturesBroker(t fqFuturesTrader, leverage int, longStopPct, shortStopPct float64) *fqFuturesBroker {
	return &fqFuturesBroker{
		t:             t,
		isCrossMargin: true,
		leverage:      leverage,
		longStopPct:   longStopPct,
		shortStopPct:  shortStopPct,
		marginSet:     map[string]bool{},
		levSet:        map[string]bool{},
		peaks:         map[string]float64{},
		entries:       map[string]float64{},
	}
}

func (b *fqFuturesBroker) invalidateCache() {
	if c, ok := b.t.(interface{ InvalidateAccountCache() }); ok {
		c.InvalidateAccountCache()
	}
	if c, ok := b.t.(interface{ InvalidatePositionCache() }); ok {
		c.InvalidatePositionCache()
	}
}

func (b *fqFuturesBroker) updatePeak(sym, side string, entry, mark float64) float64 {
	if b.at != nil {
		return b.at.fqUpdatePeakMark(sym, side, entry, mark)
	}
	if b.peaks == nil {
		b.peaks = map[string]float64{}
		b.entries = map[string]float64{}
	}
	return fqTrackPeakMap(b.peaks, b.entries, sym, side, entry, mark)
}

func (b *fqFuturesBroker) clearPeak(sym, side string) {
	if b.at != nil {
		b.at.fqClearPeakMark(sym, side)
		return
	}
	key := sym + ":" + side
	delete(b.peaks, key)
	delete(b.entries, key)
	delete(b.stops, key)
}

func (b *fqFuturesBroker) resolveStop(sym, side string, entry, mark, pct float64) (stop float64, trailing bool) {
	peak := b.updatePeak(sym, side, entry, mark)
	var fq *store.FactorQuantConfig
	var asOf string
	var targetHorizon int
	if b.at != nil && b.at.IsFactorQuantStrategy() {
		fq = b.at.config.StrategyConfig.FactorQuantConfig
		asOf = b.at.fqTargetsAsOf()
		targetHorizon = b.at.fqTargetsHorizon()
	} else {
		fq = &store.FactorQuantConfig{Market: store.FactorQuantMarketCrypto}
	}
	stop, trailing = fqComputeAdaptiveStopPrice(sym, side, entry, mark, peak, pct, fq, asOf, targetHorizon)
	if b.at != nil {
		return b.at.fqRatchetStop(sym, side, stop), trailing
	}
	if b.stops == nil {
		b.stops = map[string]float64{}
	}
	return fqRatchetStopMap(b.stops, sym, side, stop), trailing
}

func fqFloat(m map[string]interface{}, keys ...string) float64 {
	for _, k := range keys {
		if v, err := SafeFloat64(m, k); err == nil {
			return v
		}
	}
	return 0
}

func (b *fqFuturesBroker) Account() (*fqAccount, error) {
	venue := "模拟盘"
	if b.live {
		venue = "实盘"
	}
	bal, err := b.t.GetBalance()
	if err != nil {
		return nil, fmt.Errorf("读取%s余额失败：%w", venue, err)
	}
	rows, err := b.t.GetPositions()
	if err != nil {
		return nil, fmt.Errorf("读取%s持仓失败：%w", venue, err)
	}
	acct := &fqAccount{
		Balance:    fqFloat(bal, "totalWalletBalance", "wallet_balance"),
		Unrealized: fqFloat(bal, "totalUnrealizedProfit"),
		Equity:     gridAccountEquity(bal),
	}
	if acct.Equity <= 0 {
		acct.Equity = acct.Balance + acct.Unrealized
	}
	for _, row := range rows {
		sym, _ := row["symbol"].(string)
		amt := fqFloat(row, "positionAmt")
		qty := math.Abs(amt)
		if sym == "" || qty <= 0 {
			continue
		}
		side, _ := row["side"].(string)
		switch strings.ToLower(side) {
		case fqSideLong, fqSideShort:
			side = strings.ToLower(side)
		default:
			side = fqSideLong
			if amt < 0 {
				side = fqSideShort
			}
		}
		mark := fqFloat(row, "markPrice")
		lev := fqFloat(row, "leverage")
		if lev <= 0 {
			lev = float64(b.leverage)
		}
		if lev <= 0 {
			lev = 1
		}
		acct.Positions = append(acct.Positions, fqPosition{
			Symbol:     sym,
			Side:       side,
			Qty:        qty,
			Entry:      fqFloat(row, "entryPrice"),
			Mark:       mark,
			Unrealized: fqFloat(row, "unRealizedProfit"),
			Leverage:   lev,
		})
		acct.Exposure += qty * mark
	}
	sort.Slice(acct.Positions, func(i, j int) bool {
		if acct.Positions[i].Symbol != acct.Positions[j].Symbol {
			return acct.Positions[i].Symbol < acct.Positions[j].Symbol
		}
		return acct.Positions[i].Side < acct.Positions[j].Side
	})
	return acct, nil
}

func (b *fqFuturesBroker) Price(symbol string) (float64, error) { return b.t.GetMarketPrice(symbol) }

func (b *fqFuturesBroker) FormatQty(symbol string, qty, price float64) (float64, error) {
	v, err := b.FormatReduceQty(symbol, qty)
	if err != nil || v <= 0 {
		return v, err
	}
	if price > 0 {
		if mn, ok := b.t.(interface{ GetMinNotional(string) float64 }); ok {
			if floor := mn.GetMinNotional(symbol); floor > 0 && v*price < floor {
				return 0, nil
			}
		}
	}
	return v, nil
}

// FormatReduceQty rounds a reduce-only / partial-close quantity to the venue's
// step size and MIN_QTY without enforcing open-order MIN_NOTIONAL (closing
// orders on Binance USDT-M Futures are exempt from MIN_NOTIONAL).
func (b *fqFuturesBroker) FormatReduceQty(symbol string, qty float64) (float64, error) {
	text, err := b.t.FormatQuantity(symbol, qty)
	if err != nil {
		if strings.Contains(err.Error(), "MIN_QTY") {
			return 0, nil
		}
		return 0, err
	}
	v, err := strconv.ParseFloat(strings.TrimSpace(text), 64)
	if err != nil {
		return 0, fmt.Errorf("无法解析取整后的数量 %q", text)
	}
	return v, nil
}

func (b *fqFuturesBroker) Place(o fqOrder) fqResult {
	res := fqResult{Order: o}
	qty := o.Qty
	if o.CloseAll {
		qty = 0 // "close everything"; avoids a lot-size dust remainder
	}
	var raw map[string]interface{}
	var err error
	switch o.Action() {
	case "open_long", "open_short":
		if b.live && !b.marginSet[o.Symbol] {
			if ms, ok := b.t.(interface{ SetMarginMode(string, bool) error }); ok {
				if err = ms.SetMarginMode(o.Symbol, b.isCrossMargin); err != nil {
					res.Err = fmt.Sprintf("确认保证金/双向持仓模式失败：%v", err)
					return res
				}
			}
			if b.marginSet == nil {
				b.marginSet = map[string]bool{}
			}
			b.marginSet[o.Symbol] = true
		}
		// On live Binance, OpenLong/OpenShort calls SetLeverage internally;
		// calling it here too would double the 5s leverage cooldown per symbol.
		if !b.live && !b.levSet[o.Symbol] {
			if err = b.t.SetLeverage(o.Symbol, b.leverage); err != nil {
				res.Err = fmt.Sprintf("设置杠杆 %dx 失败：%v", b.leverage, err)
				return res
			}
			if b.levSet == nil {
				b.levSet = map[string]bool{}
			}
			b.levSet[o.Symbol] = true
		}
		if o.Side == fqSideLong {
			raw, err = b.t.OpenLong(o.Symbol, qty, b.leverage)
		} else {
			raw, err = b.t.OpenShort(o.Symbol, qty, b.leverage)
		}
	case "close_long":
		raw, err = b.t.CloseLong(o.Symbol, qty)
	case "close_short":
		raw, err = b.t.CloseShort(o.Symbol, qty)
	default:
		res.Err = "未知动作 " + o.Action()
		return res
	}
	if err != nil {
		res.Err = err.Error()
		if errors.Is(err, binance.ErrSubmitUnknown) {
			res.Uncertain = true
		}
		// Live OpenLong/OpenShort cancels resting stops before order submission,
		// and ErrSubmitUnknown may have filled on the exchange — immediately
		// re-ensure protection so an existing or newly filled position never sits naked.
		if b.live && (o.Kind == fqKindIncrease || errors.Is(err, binance.ErrSubmitUnknown)) {
			b.invalidateCache()
			stop := b.placeStopAfterOrder(o.Symbol, o.Side, false)
			res.StopPrice, res.StopErr, res.StopExited = stop.Price, stop.Err, stop.Exited
			if stop.Note != "" {
				res.Note = stop.Note
			}
		}
		return res
	}
	b.invalidateCache()
	res.OK = true
	res.FillQty = fqFloat(raw, "executedQty")
	res.FillPrice = fqFloat(raw, "avgPrice")
	if id, ok := raw["orderId"]; ok && id != nil {
		res.OrderID = fmt.Sprint(id)
	}
	if o.CloseAll {
		b.clearPeak(o.Symbol, o.Side)
	}
	// Opens/increases cancel protection on both paper and live Binance; reductions
	// retain it. Refresh protection from the live post-fill position snapshot.
	stop := b.placeStopAfterOrder(o.Symbol, o.Side, o.opens())
	res.StopPrice, res.StopErr, res.StopExited = stop.Price, stop.Err, stop.Exited
	res.Note = stop.Note
	return res
}

type fqStopResult struct {
	Symbol string
	Side   string
	Price  float64
	Kept   bool // existing equivalent-or-tighter live exchange stop kept without re-placing
	Exited bool
	Note   string
	Err    string
}

func fqStopSideLabel(side string) string {
	if side == fqSideLong {
		return "多"
	}
	return "空"
}

func fqFindPositionRow(rows []map[string]interface{}, sym, side string) (entry, qty, mark float64, found bool) {
	for _, row := range rows {
		if s, _ := row["symbol"].(string); s != sym {
			continue
		}
		amt := fqFloat(row, "positionAmt")
		q := math.Abs(amt)
		if q <= 0 {
			continue
		}
		ps, _ := row["side"].(string)
		ps = strings.ToLower(ps)
		if ps == "" {
			if amt > 0 {
				ps = fqSideLong
			} else {
				ps = fqSideShort
			}
		}
		if ps != side {
			continue
		}
		return fqFloat(row, "entryPrice"), q, fqFloat(row, "markPrice"), true
	}
	return 0, 0, 0, false
}

// fqEquivalentLiveStop reports whether the exchange already holds a single
// ClosePosition STOP_MARKET/STOP order for sym+side that is at least as tight
// as (or within 0.2% of) the target stop. Keeping an equal-or-tighter stop
// prevents both needless cancel/re-place gaps and accidental stop widening on
// restarts/config reloads (e.g. preserving a profit-locked trailing stop).
func fqEquivalentLiveStop(t fqFuturesTrader, sym, side string, stop float64) (float64, bool) {
	if stop <= 0 {
		return 0, false
	}
	reader, ok := t.(interface {
		GetOpenOrders(string) ([]types.OpenOrder, error)
	})
	if !ok {
		return 0, false
	}
	orders, err := reader.GetOpenOrders(sym)
	if err != nil {
		return 0, false
	}
	var matchPrice float64
	sameSideStops := 0
	for _, o := range orders {
		if o.Type != "STOP_MARKET" && o.Type != "STOP" {
			continue
		}
		if !strings.EqualFold(o.PositionSide, side) {
			continue
		}
		sameSideStops++
		if !o.ClosePosition || o.StopPrice <= 0 {
			continue
		}
		if side == fqSideLong && o.StopPrice >= stop*(1-0.002) {
			matchPrice = o.StopPrice
		} else if side == fqSideShort && o.StopPrice <= stop*(1+0.002) {
			matchPrice = o.StopPrice
		}
	}
	if sameSideStops == 1 && matchPrice > 0 {
		return matchPrice, true
	}
	return 0, false
}

func (b *fqFuturesBroker) placeStop(sym, side string) fqStopResult {
	return b.placeStopAfterOrder(sym, side, false)
}

func (b *fqFuturesBroker) placeStopAfterOrder(sym, side string, expectPos bool) fqStopResult {
	res := fqStopResult{Symbol: sym, Side: side}
	label := "止损（" + fqStopSideLabel(side) + "）"
	pct := b.shortStopPct
	if side == fqSideLong {
		pct = b.longStopPct
	}
	if pct == 0 {
		// Config changes can disable a stop that was already resting.
		if err := b.t.CancelStopLossOrdersForSide(sym, strings.ToUpper(side)); err != nil {
			res.Err = fmt.Sprintf("%s取消失败：%v", label, err)
		}
		return res
	}
	rows, err := b.t.GetPositions()
	if err != nil {
		res.Err = fmt.Sprintf("读取持仓以放置%s失败：%v", label, err)
		return res
	}
	entry, qty, mark, found := fqFindPositionRow(rows, sym, side)
	if !found && expectPos && b.live {
		if fqPostFillPositionRetryDelay > 0 {
			time.Sleep(fqPostFillPositionRetryDelay)
		}
		b.invalidateCache()
		rows, err = b.t.GetPositions()
		if err != nil {
			res.Err = fmt.Sprintf("读取持仓以放置%s失败：%v", label, err)
			return res
		}
		entry, qty, mark, found = fqFindPositionRow(rows, sym, side)
		if !found {
			res.Err = fmt.Sprintf("%s开仓后未查到持仓，未能放置止损", label)
			return res
		}
	}
	if !found {
		b.clearPeak(sym, side)
		// A filled close or a simulator-triggered exit can leave no position.
		return res
	}
	if entry <= 0 || math.IsNaN(entry) || math.IsInf(entry, 0) {
		res.Err = fmt.Sprintf("%s持仓均价无效：%v", label, entry)
		return res
	}
	if mark <= 0 || math.IsNaN(mark) || math.IsInf(mark, 0) {
		mark, err = b.t.GetMarketPrice(sym)
		if err != nil || mark <= 0 || math.IsNaN(mark) || math.IsInf(mark, 0) {
			res.Err = fmt.Sprintf("%s读取标记价格失败：%v（价格 %v）", label, err, mark)
			return res
		}
	}
	stop, _ := b.resolveStop(sym, side, entry, mark, pct)
	res.Price = stop
	if (side == fqSideLong && mark <= stop) || (side == fqSideShort && mark >= stop) {
		if side == fqSideLong {
			_, err = b.t.CloseLong(sym, 0)
		} else {
			_, err = b.t.CloseShort(sym, 0)
		}
		if err != nil {
			res.Err = fmt.Sprintf("%s止损价已越过，市价平仓失败：%v", label, err)
		} else {
			b.invalidateCache()
			b.clearPeak(sym, side)
			res.Exited = true
			res.Note = "止损价已越过，已市价平仓"
		}
		return res
	}
	if b.live {
		if existing, ok := fqEquivalentLiveStop(b.t, sym, side, stop); ok {
			res.Price = existing
			res.Kept = true
			return res
		}
	}
	if err := b.t.SetStopLoss(sym, strings.ToUpper(side), qty, stop); err != nil {
		res.Err = fmt.Sprintf("%s %.8g 放置失败：%v", label, stop, err)
	}
	return res
}

// ensureStops migrates and repairs both sides, including positions left inside
// the rebalance band. Paper SetStopLoss replaces only that side's STOP_MARKET.
func (b *fqFuturesBroker) ensureStops() []fqStopResult {
	acct, err := b.Account()
	if err != nil {
		return []fqStopResult{{Err: err.Error()}}
	}
	b.prunePeaks(acct.Positions)
	var out []fqStopResult
	for _, p := range acct.Positions {
		res := b.placeStop(p.Symbol, p.Side)
		if res.Price > 0 || res.Err != "" || res.Exited {
			out = append(out, res)
		}
	}
	return out
}

// ratchetTrailingStops updates stops on non-rebalance ticks only for positions
// whose unrealized high-water mark has entered the Chandelier trailing zone.
func (b *fqFuturesBroker) ratchetTrailingStops() []fqStopResult {
	acct, err := b.Account()
	if err != nil {
		return nil
	}
	b.prunePeaks(acct.Positions)
	if len(acct.Positions) == 0 {
		return nil
	}
	var out []fqStopResult
	for _, p := range acct.Positions {
		pct := b.shortStopPct
		if p.Side == fqSideLong {
			pct = b.longStopPct
		}
		if pct <= 0 || p.Entry <= 0 || p.Mark <= 0 {
			continue
		}
		_, trailing := b.resolveStop(p.Symbol, p.Side, p.Entry, p.Mark, pct)
		if !trailing {
			continue
		}
		res := b.placeStop(p.Symbol, p.Side)
		if res.Price > 0 || res.Err != "" || res.Exited {
			out = append(out, res)
		}
	}
	return out
}

// ------------------------------------------------------------ us: bStock paper ledger

// stockYahooSpotPrice is the price seam for paper-only cross_asset portfolios.
var stockYahooSpotPrice = usstock.FetchYahooSpotPrice

// fqStockBroker books the bStock (or Yahoo cross_asset) paper ledger (store.StockPaper).
// It has no reference to any live spot executor: at.stockTrader is never touched.
type fqStockBroker struct {
	at         *AutoTrader
	crossAsset bool
	// Costs applied to every fill (basis points): slippage moves the fill price
	// against the trade, the fee is a fraction of the notional taken from cash.
	feeBps, shortFeeBps, slipBps float64
}

func (b *fqStockBroker) now() time.Time {
	if b.at.fqNow != nil {
		return b.at.fqNow()
	}
	return time.Now()
}

func (b *fqStockBroker) Account() (*fqAccount, error) {
	at := b.at
	if at.store == nil {
		return nil, fmt.Errorf("没有存储，无法读取美股模拟账本")
	}
	_, err := at.store.StockPaper().EnsureAccount(at.id, at.initialBalance)
	if err != nil {
		return nil, fmt.Errorf("读取美股模拟账本失败：%w", err)
	}
	open, err := at.store.StockPaper().ListOpen(at.id)
	if err != nil {
		return nil, fmt.Errorf("读取美股模拟持仓失败：%w", err)
	}
	out := &fqAccount{}
	marks := make([]float64, len(open))
	sides := make([]string, len(open))
	for i, p := range open {
		if p.EffectiveSide() == store.StockPaperShort {
			sides[i] = fqSideShort
		} else {
			sides[i] = fqSideLong
		}
	}
	if len(open) > 0 {
		const fqQuoteConcurrency = 6
		workers := len(open)
		if workers > fqQuoteConcurrency {
			workers = fqQuoteConcurrency
		}
		jobs := make(chan int)
		var wg sync.WaitGroup
		for w := 0; w < workers; w++ {
			wg.Add(1)
			go func() {
				defer wg.Done()
				for idx := range jobs {
					p := open[idx]
					side := sides[idx]
					// Refresh the mark so equity snapshots between rebalances move with the
					// market; a failed quote falls back to the last cached / average price.
					mark, _ := b.PriceForSide(p.Symbol, side)
					if mark <= 0 {
						if side == fqSideShort {
							mark = at.stock.perpPrice(p.Symbol)
						} else {
							mark = at.stock.price(p.Symbol)
						}
					}
					if mark <= 0 {
						mark = p.AvgPrice
					}
					marks[idx] = mark
				}
			}()
		}
		for i := range open {
			jobs <- i
		}
		close(jobs)
		wg.Wait()
	}
	marketValue := 0.0
	for i, p := range open {
		side, mark := sides[i], marks[i]
		b.applyFunding(p, mark, false)
		out.Positions = append(out.Positions, fqPosition{
			Symbol: p.Symbol, Side: side, Qty: p.Quantity, Entry: p.AvgPrice, Mark: mark,
			Stop: p.Stop, InitialStop: p.InitialStop,
		})
		out.Exposure += p.Quantity * mark
		pnl := (mark - p.AvgPrice) * p.Quantity
		if side == fqSideShort {
			pnl = -pnl
		}
		out.Unrealized += pnl
		marketValue += p.MarketValue(mark)
	}
	// Funding changes cash, so read it after settling every open short.
	acct, err := at.store.StockPaper().GetAccount(at.id)
	if err != nil || acct == nil {
		return nil, fmt.Errorf("读取美股模拟现金失败：%v", err)
	}
	out.Balance, out.Equity = acct.Cash, acct.Cash+marketValue
	return out, nil
}

// applyFunding serializes settlement across the loop and API readers. Failed
// attempts also consume the 30-minute allowance, preventing retry storms.
// Reductions bypass the allowance and always settle before changing quantity.
func (b *fqStockBroker) applyFunding(p *store.StockPaperPosition, mark float64, force bool) {
	if p.EffectiveSide() != store.StockPaperShort {
		return
	}
	at, now := b.at, b.now()
	at.fq.fundingMu.Lock()
	defer at.fq.fundingMu.Unlock()
	if at.fq.fundingAt == nil {
		at.fq.fundingAt = map[int64]time.Time{}
	}
	if last, ok := at.fq.fundingAt[p.ID]; !force && ok && now.Sub(last) < 30*time.Minute {
		return
	}
	at.fq.fundingAt[p.ID] = now
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	if err := at.stockApplyFunding(ctx, p, mark, now); err != nil {
		logger.Warnf("⚠️ [%s] factor_quant 空头资金费结算失败 %s：%v", at.name, p.Symbol, err)
	}
}

// PriceForSide keeps short sizing and marks on the perpetual quote. Spot
// prices retain their existing path; no executor is involved in either read.
func (b *fqStockBroker) PriceForSide(symbol, side string) (float64, error) {
	if side != fqSideShort {
		return b.Price(symbol)
	}
	if b.crossAsset {
		return 0, fmt.Errorf("跨资产模拟账本只做多：%s", symbol)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	info, ok := stockLookupSymbol(ctx, symbol)
	if !ok || info.PerpSymbol == "" {
		return 0, fmt.Errorf("NOT_SHORTABLE: %s", symbol)
	}
	q, err := stockGetPerpQuote(ctx, info.PerpSymbol)
	if err != nil {
		return 0, err
	}
	if q == nil || q.Price <= 0 || math.IsNaN(q.Price) || math.IsInf(q.Price, 0) {
		return 0, fmt.Errorf("%s 没有有效的永续价格", symbol)
	}
	b.at.stock.setPerpPrice(symbol, q.Price)
	return q.Price, nil
}

func (b *fqStockBroker) Price(symbol string) (float64, error) {
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	if b.crossAsset {
		p, err := stockYahooSpotPrice(ctx, symbol)
		if err != nil {
			return 0, err
		}
		if p <= 0 || math.IsNaN(p) || math.IsInf(p, 0) {
			return 0, fmt.Errorf("%s 没有有效的 Yahoo 价格", symbol)
		}
		b.at.stock.setPrice(symbol, p)
		return p, nil
	}
	q, err := stockGetQuote(ctx, symbol)
	if err != nil {
		return 0, err
	}
	if q == nil || q.BStockPrice <= 0 {
		return 0, fmt.Errorf("%s 没有有效的 bStock 价格", symbol)
	}
	b.at.stock.setPrice(symbol, q.BStockPrice)
	return q.BStockPrice, nil
}

func (b *fqStockBroker) FormatQty(symbol string, qty, price float64) (float64, error) {
	if b.crossAsset {
		q := floorStep(qty, 0.000001)
		if q <= 0 || (price > 0 && q*price < 1.0) {
			return 0, nil
		}
		return q, nil
	}
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	info, ok := stockLookupSymbol(ctx, symbol)
	if !ok {
		return 0, fmt.Errorf("%s 不是已上市的 bStock 交易对", symbol)
	}
	// The registry currently exposes only bStock lot/minimum filters, no perp
	// step/minimum. Use those for both sides until perp filters are available;
	// FormatQty has no side parameter, so no target-side state is needed.
	q := floorStep(qty, info.StepSize)
	if q <= 0 || (info.MinQty > 0 && q < info.MinQty) {
		return 0, nil
	}
	if price > 0 && info.MinNotional > 0 && q*price < info.MinNotional {
		return 0, nil
	}
	return q, nil
}

func (b *fqStockBroker) Place(o fqOrder) fqResult {
	res := fqResult{Order: o}
	at := b.at
	if at.store == nil {
		res.Err = "没有存储"
		return res
	}
	if o.Side != fqSideLong {
		fq := at.config.StrategyConfig.FactorQuantConfig
		if !b.crossAsset && o.Side == fqSideShort && fq.IsUS() && fq.EffectiveUSShortMode() == "paper" {
			return b.placeShort(o)
		}
		if b.crossAsset {
			res.Err = "跨资产模拟账本只做多"
		} else {
			res.Err = "美股模拟账本只做多"
		}
		return res
	}
	if o.Price <= 0 {
		res.Err = "缺少价格"
		return res
	}
	now := b.now()
	led := at.store.StockPaper()
	note := fmt.Sprintf("模拟账本成交（滑点 %.4g bp，手续费 %.4g bp）", b.slipBps, b.feeBps)
	if o.opens() {
		fill := o.Price * (1 + b.slipBps/10000) // buy: adverse = higher
		acct, err := led.GetAccount(at.id)
		if err != nil || acct == nil {
			res.Err = fmt.Sprintf("读取模拟现金失败：%v", err)
			return res
		}
		cost := o.Qty * fill
		fee := cost * b.feeBps / 10000
		if cost+fee > acct.Cash+1e-9 {
			res.Err = fmt.Sprintf("模拟现金不足：需要 %.2f（含手续费 %.2f），可用 %.2f", cost+fee, fee, acct.Cash)
			return res
		}
		pos, fee, err := led.OpenOrAddWithFee(at.id, o.Symbol, o.Qty, fill, 0, 0, b.feeBps, now)
		if err != nil {
			res.Err = err.Error()
			return res
		}
		stopPrice, _, stopErr := b.syncPositionStop(pos, fill, now)
		if stopErr != nil {
			res.StopErr = stopErr.Error()
		}
		at.fqInvalidateUIAccountCache()
		res.OK, res.FillQty, res.FillPrice, res.Fee, res.StopPrice, res.Note = true, o.Qty, fill, fee, stopPrice, note
		return res
	}
	qty := o.Qty
	if o.CloseAll {
		qty = 0
	}
	fill := o.Price * (1 - b.slipBps/10000) // sell: adverse = lower
	_, _, fee, err := led.ReduceWithFee(at.id, o.Symbol, qty, fill, b.feeBps, now, "factor_quant_rebalance")
	if err != nil {
		res.Err = err.Error()
		return res
	}
	if o.CloseAll {
		at.fqClearPeakMark(o.Symbol, fqSideLong)
	}
	at.fqInvalidateUIAccountCache()
	res.OK, res.FillQty, res.FillPrice, res.Fee, res.Note = true, o.Qty, fill, fee, note
	return res
}

func (b *fqStockBroker) placeShort(o fqOrder) fqResult {
	res := fqResult{Order: o}
	// Always fetch a fresh perpetual quote, including when the planner has a
	// cached price. This path writes only store.StockPaper, never an executor.
	price, err := b.PriceForSide(o.Symbol, fqSideShort)
	if err != nil {
		res.Err = err.Error()
		return res
	}
	at, now := b.at, b.now()
	led := at.store.StockPaper()
	fill, fee := price*(1-b.slipBps/10000), 0.0
	var openedPos *store.StockPaperPosition
	if o.opens() {
		openedPos, fee, err = led.OpenOrAddSideWithFee(at.id, o.Symbol, store.StockPaperShort, o.Qty, fill, 0, 0, b.shortFeeBps, now)
	} else {
		rows, readErr := led.ListOpen(at.id)
		if readErr != nil {
			res.Err = readErr.Error()
			return res
		}
		for _, p := range rows {
			if p.Symbol == o.Symbol && p.EffectiveSide() == store.StockPaperShort {
				b.applyFunding(p, price, true)
				break
			}
		}
		qty := o.Qty
		if o.CloseAll {
			qty = 0
		}
		fill = price * (1 + b.slipBps/10000)
		_, _, fee, err = led.ReduceSideWithFee(at.id, o.Symbol, store.StockPaperShort, qty, fill, b.shortFeeBps, now, "factor_quant_rebalance")
		if err == nil && o.CloseAll {
			at.fqClearPeakMark(o.Symbol, fqSideShort)
		}
	}
	if err != nil {
		res.Err = err.Error()
		return res
	}
	if openedPos != nil {
		stopPrice, _, stopErr := b.syncPositionStop(openedPos, fill, now)
		res.StopPrice = stopPrice
		if stopErr != nil {
			res.StopErr = stopErr.Error()
		}
	}
	at.fqInvalidateUIAccountCache()
	res.OK, res.FillQty, res.FillPrice, res.Fee = true, o.Qty, fill, fee
	res.Note = fmt.Sprintf("模拟永续账本成交（滑点 %.4g bp，手续费 %.4g bp）", b.slipBps, b.shortFeeBps)
	return res
}

// syncPositionStop computes the active protective stop for an open US paper
// position and persists it to stock_paper_positions (stamping initial_stop once)
// whenever the stored stop differs or stops have been disabled.
func (b *fqStockBroker) syncPositionStop(p *store.StockPaperPosition, mark float64, now time.Time) (stop float64, updated bool, err error) {
	at := b.at
	if at == nil || at.store == nil || !at.IsFactorQuantStrategy() || p == nil || p.Quantity <= 0 || p.AvgPrice <= 0 {
		return 0, false, nil
	}
	fq := at.config.StrategyConfig.FactorQuantConfig
	side, storeSide := fqSideLong, store.StockPaperLong
	pct := fq.EffectiveLongStopPct()
	if p.EffectiveSide() == store.StockPaperShort {
		side, storeSide = fqSideShort, store.StockPaperShort
		pct = fq.EffectiveShortStopPct()
	}
	led := at.store.StockPaper()
	if pct <= 0 {
		if p.Stop > 0 {
			if err := led.SetProtectionSide(at.id, p.Symbol, storeSide, 0, 0, now); err != nil {
				return 0, false, fmt.Errorf("止损（%s）清除失败：%w", fqStopSideLabel(side), err)
			}
			return 0, true, nil
		}
		return 0, false, nil
	}
	if mark <= 0 || math.IsNaN(mark) || math.IsInf(mark, 0) {
		mark = p.AvgPrice
	}
	peak := at.fqUpdatePeakMark(p.Symbol, side, p.AvgPrice, mark)
	stop, _ = fqComputeAdaptiveStopPrice(p.Symbol, side, p.AvgPrice, mark, peak, pct, fq, at.fqTargetsAsOf(), at.fqTargetsHorizon())
	stop = at.fqRatchetStop(p.Symbol, side, stop)
	if stop <= 0 {
		return 0, false, nil
	}
	if math.Abs(p.Stop-stop) > 1e-9 || p.InitialStop <= 0 {
		if err := led.SetProtectionSide(at.id, p.Symbol, storeSide, stop, 0, now); err != nil {
			return stop, false, fmt.Errorf("止损（%s）%.8g 持久化失败：%w", fqStopSideLabel(side), stop, err)
		}
		return stop, true, nil
	}
	return stop, false, nil
}

// ensureStops evaluates initial/volatility-adaptive and Chandelier trailing stops
// on open US paper positions, persists updated stop levels to stock_paper_positions
// for UI/API visibility, and closes any breached position at market in the paper ledger.
func (b *fqStockBroker) ensureStops() []fqStopResult {
	at := b.at
	if at == nil || at.store == nil || !at.IsFactorQuantStrategy() {
		return nil
	}
	fq := at.config.StrategyConfig.FactorQuantConfig
	open, err := at.store.StockPaper().ListOpen(at.id)
	if err != nil {
		return nil
	}
	active := make(map[string]bool)
	for _, p := range open {
		if p != nil {
			side := fqSideLong
			if p.EffectiveSide() == store.StockPaperShort {
				side = fqSideShort
			}
			active[p.Symbol+":"+side] = true
		}
	}
	at.fq.mu.Lock()
	fqPrunePeakMaps(at.fq.peaks, at.fq.entries, at.fq.stops, active)
	at.fq.mu.Unlock()
	if len(open) == 0 {
		return nil
	}
	now := b.now()
	led := at.store.StockPaper()
	asOf := at.fqTargetsAsOf()
	var out []fqStopResult
	uiDirty := false
	for _, p := range open {
		if p == nil || p.Quantity <= 0 || p.AvgPrice <= 0 {
			continue
		}
		side, storeSide := fqSideLong, store.StockPaperLong
		pct := fq.EffectiveLongStopPct()
		if p.EffectiveSide() == store.StockPaperShort {
			side, storeSide = fqSideShort, store.StockPaperShort
			pct = fq.EffectiveShortStopPct()
		}
		if pct <= 0 {
			if p.Stop > 0 {
				if cerr := led.SetProtectionSide(at.id, p.Symbol, storeSide, 0, 0, now); cerr != nil {
					out = append(out, fqStopResult{
						Symbol: p.Symbol, Side: side,
						Err: fmt.Sprintf("止损（%s）清除失败：%v", fqStopSideLabel(side), cerr),
					})
				} else {
					uiDirty = true
				}
			}
			continue
		}
		mark, _ := b.PriceForSide(p.Symbol, side)
		if mark <= 0 {
			if side == fqSideShort {
				mark = at.stock.perpPrice(p.Symbol)
			} else {
				mark = at.stock.price(p.Symbol)
			}
		}
		if mark <= 0 || math.IsNaN(mark) || math.IsInf(mark, 0) {
			// Even if quote read fails transiently, still persist an unset initial stop
			// based on AvgPrice so the UI/DB never shows an unprotected 0 stop.
			if p.Stop <= 0 || p.InitialStop <= 0 {
				stop, updated, perr := b.syncPositionStop(p, p.AvgPrice, now)
				if perr != nil {
					out = append(out, fqStopResult{Symbol: p.Symbol, Side: side, Price: stop, Err: perr.Error()})
				} else if updated && stop > 0 {
					uiDirty = true
					out = append(out, fqStopResult{Symbol: p.Symbol, Side: side, Price: stop})
				}
			}
			continue
		}
		peak := at.fqUpdatePeakMark(p.Symbol, side, p.AvgPrice, mark)
		stop, _ := fqComputeAdaptiveStopPrice(p.Symbol, side, p.AvgPrice, mark, peak, pct, fq, asOf, at.fqTargetsHorizon())
		stop = at.fqRatchetStop(p.Symbol, side, stop)
		if stop <= 0 {
			continue
		}
		if (side == fqSideLong && mark <= stop) || (side == fqSideShort && mark >= stop) {
			res := fqStopResult{Symbol: p.Symbol, Side: side, Price: stop}
			var cerr error
			if side == fqSideLong {
				fill := mark * (1 - b.slipBps/10000)
				_, _, _, cerr = led.ReduceWithFee(at.id, p.Symbol, 0, fill, b.feeBps, now, "factor_quant_stop")
			} else {
				b.applyFunding(p, mark, true)
				fill := mark * (1 + b.slipBps/10000)
				_, _, _, cerr = led.ReduceSideWithFee(at.id, p.Symbol, store.StockPaperShort, 0, fill, b.shortFeeBps, now, "factor_quant_stop")
			}
			if cerr != nil {
				res.Err = fmt.Sprintf("止损（%s）止损价已越过，市价平仓失败：%v", fqStopSideLabel(side), cerr)
			} else {
				at.fqClearPeakMark(p.Symbol, side)
				uiDirty = true
				res.Exited = true
				res.Note = "止损价已越过，已市价平仓"
			}
			out = append(out, res)
			continue
		}
		if math.Abs(p.Stop-stop) > 1e-9 || p.InitialStop <= 0 {
			if perr := led.SetProtectionSide(at.id, p.Symbol, storeSide, stop, 0, now); perr != nil {
				out = append(out, fqStopResult{
					Symbol: p.Symbol, Side: side, Price: stop,
					Err: fmt.Sprintf("止损（%s）%.8g 持久化失败：%v", fqStopSideLabel(side), stop, perr),
				})
			} else {
				uiDirty = true
				out = append(out, fqStopResult{Symbol: p.Symbol, Side: side, Price: stop})
			}
		}
	}
	if uiDirty {
		at.fqInvalidateUIAccountCache()
	}
	return out
}

// ------------------------------------------------------------ orchestration

// fqRebalanceReport is everything one rebalance attempt produced.
type fqRebalanceReport struct {
	Targets *quantTargets
	Regime  fqRegimeInfo
	Before  *fqAccount
	After   *fqAccount
	Plan    fqPlan
	Results []fqResult
	Stops   []fqStopResult // protection checks, independent of planned market orders
	// PriceErrs: symbols whose price could not be read (planned around).
	PriceErrs map[string]string
	Warnings  []string // execution anomalies retained in tick notes and records
	Aborted   bool     // stopped mid-execution after placing at least one order
	// Err: the attempt aborted before any order (account or plan inputs unavailable).
	Err error
}

func (r *fqRebalanceReport) withWarnings(message string) string {
	if len(r.Warnings) > 0 {
		return message + "；" + strings.Join(r.Warnings, "；")
	}
	return message
}

func (r *fqRebalanceReport) failedCount() int {
	n := 0
	for _, res := range r.Results {
		if res.failed() {
			n++
		}
	}
	for _, stop := range r.Stops {
		if stop.Err != "" {
			n++
		}
	}
	return n
}

// fqRunRebalance plans against the broker's account and executes every order
// in sequence; one failing order never stops the rest (except a failed close
// gates the opposite-side open on the same symbol to avoid unintended hedging).
func fqRunRebalance(b fqBroker, t *quantTargets, bandCfg fqPlanConfig) *fqRebalanceReport {
	rep := &fqRebalanceReport{Targets: t, PriceErrs: map[string]string{}}
	before, err := b.Account()
	if err != nil {
		rep.Err = err
		return rep
	}
	if (before.Equity <= 0 && !bandCfg.Flatten) || math.IsNaN(before.Equity) || math.IsInf(before.Equity, 0) {
		rep.Err = fmt.Errorf("账户权益 %.4f 无效，不调仓", before.Equity)
		return rep
	}
	rep.Before = before
	if bandCfg.ExposureLedger != nil {
		bandCfg.ExposureLedger.SetBaseExposure(fqAccountExposure(before))
	}

	symbols := map[string]bool{}
	for s, w := range t.Weights {
		if w != 0 {
			symbols[s] = true
		}
	}
	for _, p := range before.Positions {
		symbols[p.Symbol] = true
	}
	names := make([]string, 0, len(symbols))
	for s := range symbols {
		names = append(names, s)
	}
	sort.Strings(names)
	prices := map[string]float64{}
	priceSides := map[string]string{}
	sided, hasSidePrices := b.(interface {
		PriceForSide(string, string) (float64, error)
	})
	for _, s := range names {
		var p float64
		var perr error
		if hasSidePrices {
			side := fqSideOf(fqSign(t.Weights[s]))
			if t.Weights[s] == 0 {
				for _, pos := range before.Positions {
					if pos.Symbol == s {
						side = pos.Side
						break
					}
				}
			}
			p, perr = sided.PriceForSide(s, side)
			priceSides[s] = side
		} else {
			p, perr = b.Price(s)
		}
		if perr != nil || p <= 0 || math.IsNaN(p) || math.IsInf(p, 0) {
			if perr == nil {
				perr = fmt.Errorf("价格 %v 无效", p)
			}
			rep.PriceErrs[s] = perr.Error()
			continue
		}
		prices[s] = p
	}

	planEquity := before.Equity
	if bandCfg.CostRate > 0 {
		planEquity /= 1 + bandCfg.CostRate
	}
	weights := t.Weights
	var redistSkips []fqSkip
	if !bandCfg.Flatten && !bandCfg.Rolling && len(t.Weights) > 0 && planEquity > 0 {
		cf := bandCfg.CapitalFraction
		if cf <= 0 || cf > 1 {
			cf = 1
		}
		var redistWarnings []string
		weights, redistSkips, redistWarnings = fqRedistributeUntradableWeights(
			before.Positions, planEquity*cf, prices, t.Weights, bandCfg.MinOrder, bandCfg.LongOnly, t.Rule.MaxNameWeight, b.FormatQty,
		)
		if len(redistWarnings) > 0 {
			rep.Warnings = append(rep.Warnings, redistWarnings...)
			for _, w := range redistWarnings {
				logger.Infof("📐 factor_quant %s", w)
			}
		}
	}
	planOrders := fqPlanOrders
	twoSided := fqTwoSidedSymbols(before.Positions)
	if len(twoSided) > 0 {
		warning := fmt.Sprintf("检测到双边持仓 %s，按两侧核对目标", strings.Join(twoSided, ", "))
		rep.Warnings = append(rep.Warnings, warning)
		logger.Warnf("⚠️ factor_quant %s", warning)
	}
	if bandCfg.Retry || len(twoSided) > 0 {
		planOrders = fqPlanRetryOrders
	}
	rep.Plan = planOrders(fqPlanInput{
		Positions:       before.Positions,
		Equity:          planEquity,
		Prices:          prices,
		Weights:         weights,
		CapitalFraction: bandCfg.CapitalFraction,
		Band:            bandCfg.Band,
		MinOrder:        bandCfg.MinOrder,
		LongOnly:        bandCfg.LongOnly,
		Flatten:         bandCfg.Flatten,
		TPLocked:        bandCfg.TPLocked,
		Format:          b.FormatQty,
	})
	if len(redistSkips) > 0 {
		seen := make(map[string]bool, len(rep.Plan.Skips))
		for _, s := range rep.Plan.Skips {
			seen[s.Symbol] = true
		}
		for _, s := range redistSkips {
			if !seen[s.Symbol] {
				rep.Plan.Skips = append(rep.Plan.Skips, s)
				seen[s.Symbol] = true
			}
		}
		sort.Slice(rep.Plan.Skips, func(i, j int) bool { return rep.Plan.Skips[i].Symbol < rep.Plan.Skips[j].Symbol })
	}
	liveBroker := false
	if fb, ok := b.(*fqFuturesBroker); ok && fb.live {
		liveBroker = true
	}
	failedCloses := map[string]bool{}
	firstOrderNotified := false
	for idx, o := range rep.Plan.Orders {
		if bandCfg.ShouldStop != nil && bandCfg.ShouldStop() {
			if len(rep.Results) == 0 {
				rep.Err = fmt.Errorf("收到停止信号，取消本轮调仓")
				return rep
			}
			rep.Aborted = true
			warning := "收到停止信号，中止剩余调仓订单"
			rep.Warnings = append(rep.Warnings, warning)
			logger.Warnf("⚠️ factor_quant %s", warning)
			break
		}
		if liveBroker && o.opens() && failedCloses[o.Symbol] {
			errMsg := "同标的反向平仓失败，跳过新开仓以避免双边锁仓"
			logger.Warnf("⚠️ factor_quant %s 跳过：%s", o.summary(), errMsg)
			rep.Results = append(rep.Results, fqResult{Order: o, Err: errMsg})
			continue
		}
		// A direction flip was sized using the target side's venue. Refresh the
		// old side's close price so a long sale still uses the bStock quote.
		if side := priceSides[o.Symbol]; side != "" && side != o.Side {
			price, err := sided.PriceForSide(o.Symbol, o.Side)
			if err != nil {
				if o.Kind == fqKindClose {
					failedCloses[o.Symbol] = true
				}
				rep.Results = append(rep.Results, fqResult{Order: o, Err: err.Error()})
				continue
			}
			o.Price, o.Notional = price, o.Qty*price
		}
		var releaseReserve func()
		resKey := ""
		if bandCfg.ExposureLedger != nil && o.opens() && o.Notional > 0 {
			asOf := ""
			if t != nil {
				asOf = t.AsOf
			}
			resKey = fmt.Sprintf("%s:%s:%s:%s:%d", asOf, o.Symbol, o.Side, o.Kind, idx)
			var ok bool
			releaseReserve, ok = bandCfg.ExposureLedger.Reserve(resKey, o.Symbol, o.Side, o.Notional, false)
			if !ok {
				errMsg := fmt.Sprintf("风险预留额度不足（现有敞口 %.2f + 已预留 %.2f + 本单 %.2f），跳过新增敞口", bandCfg.ExposureLedger.BaseExposure(), bandCfg.ExposureLedger.ReservedTotal(), o.Notional)
				logger.Warnf("⚠️ factor_quant %s 跳过：%s", o.summary(), errMsg)
				rep.Results = append(rep.Results, fqResult{Order: o, Err: errMsg})
				continue
			}
		}
		if !firstOrderNotified && bandCfg.OnFirstOrder != nil {
			firstOrderNotified = true
			bandCfg.OnFirstOrder()
		}
		res := b.Place(o)
		if bandCfg.ExposureLedger != nil && res.OK && !res.Uncertain {
			filledNotional := res.FillQty * res.FillPrice
			if filledNotional <= 0 {
				filledNotional = o.Notional
			}
			// Update baseExposure BEFORE releasing the reservation so no gap exists
			// between confirmed fills and subsequent sequential opens.
			if o.opens() {
				bandCfg.ExposureLedger.AddBaseExposure(filledNotional)
			} else if o.Kind == fqKindClose || o.Kind == fqKindReduce {
				bandCfg.ExposureLedger.SubBaseExposure(filledNotional)
			}
		}
		if releaseReserve != nil {
			if res.Uncertain {
				bandCfg.ExposureLedger.MarkUncertain(resKey)
				logger.Warnf("⚠️ factor_quant %s 返回 SubmitUnknown（reservation=%s，orderID=%s），保持敞口预留 %.2f 直至权威订单对账确认", o.summary(), resKey, res.OrderID, o.Notional)
			} else {
				releaseReserve()
			}
		}
		if o.Kind == fqKindClose && res.Err != "" {
			failedCloses[o.Symbol] = true
		}
		if res.failed() {
			logger.Warnf("⚠️ factor_quant %s 失败：%s %s", o.summary(), res.Err, res.StopErr)
		}
		rep.Results = append(rep.Results, res)
	}
	if after, aerr := b.Account(); aerr == nil {
		rep.After = after
		if bandCfg.ExposureLedger != nil && after != nil {
			bandCfg.ExposureLedger.SetBaseExposure(fqAccountExposure(after))
		}
	}
	return rep
}

// fqPlanConfig carries the resolved knobs of a rebalance.
type fqPlanConfig struct {
	CapitalFraction float64
	Band            float64
	MinOrder        float64
	LongOnly        bool
	Flatten         bool           // risk reduction only: close all sides even with nonpositive equity
	Retry           bool           // reconcile both sides left by a partially failed direction flip
	Rolling         bool           // intra-horizon rolling replacement pass (skip full-book redistribution)
	TPLocked        map[string]int    // "SYMBOL:side" -> 1|2 from current-cycle take-profit; blocks open/increase
	ExposureLedger  *fqExposureLedger // optional in-flight risk reservation ledger; nil = unconstrained
	// CostRate (fraction) is the round-trip-ish cost buffer of fee-charging
	// venues: the planner sizes against equity/(1+CostRate) so a fully invested
	// target is still affordable once slippage and fees are paid from cash.
	CostRate float64
	// ShouldStop, when non-nil and returning true, aborts remaining orders
	// cleanly so stopping a live trader does not continue submitting orders.
	ShouldStop func() bool
	// OnFirstOrder runs once immediately before submitting the very first
	// planned order (used to durably claim ownership before live execution).
	OnFirstOrder func()
}

// compile-time guards: the crypto broker wraps either the paper simulator or
// (when explicitly opted in via allow_live) live Binance Futures.
var (
	_ fqFuturesTrader = (*paper.PaperFuturesTrader)(nil)
	_ fqFuturesTrader = (*binance.FuturesTrader)(nil)
)

func fqPrunePeakMaps(peaks, entries, stops map[string]float64, active map[string]bool) {
	for key := range peaks {
		if !active[key] {
			delete(peaks, key)
			delete(entries, key)
			delete(stops, key)
		}
	}
}
func (b *fqFuturesBroker) prunePeaks(positions []fqPosition) {
	active := make(map[string]bool, len(positions))
	for _, p := range positions {
		active[p.Symbol+":"+p.Side] = true
	}
	if b.at != nil {
		b.at.fq.mu.Lock()
		defer b.at.fq.mu.Unlock()
		fqPrunePeakMaps(b.at.fq.peaks, b.at.fq.entries, b.at.fq.stops, active)
	} else {
		fqPrunePeakMaps(b.peaks, b.entries, b.stops, active)
	}
}
