package trader

import (
	"context"
	"fmt"
	"math"
	"nofx/market/usstock"
	"nofx/store"
	"strings"
	"sync"
	"time"

	"nofx/logger"
	"nofx/trader/types"

	notify "nofx/telegram/notify"
)

// us_stock (design 2026-10-09 §5/§6): the 60s protection tick and resting
// limit-entry reconciliation.

// lockWithContext queues on the mutex; a cancelled waiter releases its acquisition.
func lockWithContext(ctx context.Context, mu *sync.Mutex) bool {
	if ctx.Err() != nil {
		return false
	}
	if mu.TryLock() {
		return true
	}
	// An unbuffered handoff transfers ownership only to a waiting caller.
	acquired := make(chan struct{})
	go func() {
		mu.Lock()
		select {
		case acquired <- struct{}{}:
		case <-ctx.Done():
			mu.Unlock()
		}
	}()
	select {
	case <-acquired:
		if ctx.Err() != nil {
			mu.Unlock()
			return false
		}
		return true
	case <-ctx.Done():
		return false
	}
}

// stockProtectionTick re-places missing protection, sells at market when the
// price sits below the stop and the stop order has not filled for
// stockStopFallbackTicks ticks (program fallback), and in paper mode simulates
// stop / take-profit fills.
func (at *AutoTrader) stockProtectionTick(ctx context.Context) {
	mu := at.stockMutex()
	// Stock cycles and ticks share a goroutine; queue behind account peers.
	started := time.Now()
	if !lockWithContext(ctx, mu) {
		return
	}
	defer mu.Unlock()
	if waited := time.Since(started); waited > stockProtectInterval {
		logger.Warnf("⚠️ [%s] us_stock protection tick waited %s for the account execution lock", at.name, waited)
	}
	if !at.stockRunning() || at.stock.cfg == nil || ctx.Err() != nil {
		return
	}
	now := at.stockClock()
	at.stock.tickCount++
	logf := func(format string, args ...interface{}) {
		logger.Infof("🇺🇸 [%s] %s%s", at.name, stockPrefix(at.stockPaper()), fmt.Sprintf(format, args...))
	}
	if at.stockPaper() {
		at.stockTickPaper(ctx, now, logf)
	} else {
		at.stockTickLive(ctx, now, logf)
	}
}

func (at *AutoTrader) stockTickPaper(ctx context.Context, now time.Time, logf func(string, ...interface{})) {
	at.stockRemindUnprotectedLive(now)
	open, err := at.store.StockPaper().ListOpen(at.id)
	if err != nil {
		logf("paper tick: %v", err)
		return
	}
	for _, p := range open {
		short := p.EffectiveSide() == store.StockPaperShort
		price := 0.0
		if short {
			info, ok := stockLookupSymbol(ctx, p.Symbol)
			if !ok || info.PerpSymbol == "" {
				logf("paper tick: NOT_SHORTABLE %s", p.Symbol)
				continue
			}
			q, err := stockGetPerpQuote(ctx, info.PerpSymbol)
			if err != nil || q == nil || q.Price <= 0 {
				logf("paper tick perp price %s unavailable: %v", p.Symbol, err)
				continue
			}
			price = q.Price
			at.stock.setPerpPrice(p.Symbol, price)
			// A funding read failure must not skip the stop/TP check below.
			// Throttle periodic polls and back off on errors (e.g. 403 bursts).
			if err := at.stockTickApplyFunding(ctx, p, price, now); err != nil {
				logf("paper funding %s: %v", p.Symbol, err)
			}
		} else {
			q, err := stockGetQuote(ctx, p.Symbol)
			if err != nil || q == nil || q.BStockPrice <= 0 {
				logf("paper tick price %s unavailable: %v", p.Symbol, err)
				continue
			}
			price = q.BStockPrice
			at.stock.setPrice(p.Symbol, price)
		}
		fill, reason := 0.0, ""
		switch {
		case short && p.Stop > 0 && price >= p.Stop:
			fill, reason = math.Max(p.Stop, price), "stop_loss"
		case !short && p.Stop > 0 && price <= p.Stop:
			fill, reason = math.Min(p.Stop, price), "stop_loss"
		case short && p.TakeProfit > 0 && price <= p.TakeProfit:
			fill, reason = p.TakeProfit, "take_profit"
		case !short && p.TakeProfit > 0 && price >= p.TakeProfit:
			fill, reason = p.TakeProfit, "take_profit"
		}
		if reason == "" {
			continue
		}
		out, err := at.stockSellPaper(p.Symbol, 0, fill, reason, now)
		if err != nil {
			logf("paper %s sell failed: %v", reason, err)
			continue
		}
		out.Qty = p.Quantity
		logf("%s %s: sold %.6f at %.4f (pnl %.2f)", reason, p.Symbol, p.Quantity, fill, out.PnL)
		at.stockNotifyTrade(true, map[string]string{"stop_loss": "止损触发", "take_profit": "止盈触发"}[reason], p.Symbol, out, "")
	}
	if at.stock.tickCount%stockSnapshotEvery == 0 {
		if st, err := at.stockGatherPaper(nil); err == nil {
			at.saveStockEquity(now, st)
		}
	}
}

func (at *AutoTrader) stockTickLive(ctx context.Context, now time.Time, logf func(string, ...interface{})) {
	quarantined, err := at.reconcileStockPendings(ctx, now, logf)
	if err != nil {
		return
	}
	st, err := at.stockGatherLiveWithQuarantine(ctx, now, true, true, quarantined)
	if err != nil {
		logf("tick: %v", err)
		return
	}
	for _, n := range st.Notes {
		logf("%s", n)
	}
	for _, h := range st.sortedHoldings() {
		if h.Quarantined {
			continue
		}
		price := h.Mark
		if p, e := at.stockTrader.GetMarketPrice(h.Symbol); e == nil && p > 0 {
			price = p
		}
		at.stock.setPrice(h.Symbol, price)
		h.Mark = price
		switch {
		case h.ProtMissing:
			// A remainder the exchange cannot sell cannot be protected either:
			// write it off (no order) instead of retrying placement every tick.
			if at.stockUnsellable(h.Symbol, h.Owned, price, stockSymbolInfo(ctx, h.Symbol)) {
				at.stockFallbackSell(ctx, h, now, logf, "remainder below the exchange minimum")
				continue
			}
			stop, tp := at.persistedStop(h.Symbol, h)
			if stop <= 0 {
				stockNotify("ALERT", at.name, fmt.Sprintf("<b>🚨 美股持仓无保护单且无已知止损 %s</b>\n<i>请人工处理</i>", notify.Escape(h.Symbol)))
				continue
			}
			if price > 0 && price <= stop {
				if !h.ProtectionVerified {
					stockNotify("ALERT", at.name, fmt.Sprintf("美股 %s 保护单缺失，但本轮无已核实的无成交订单记录；暂停兜底卖出并重试", notify.Escape(h.Symbol)))
					continue
				}
				at.stockFallbackSell(ctx, h, now, logf, "no protection and price below stop")
				continue
			}
			if err := at.stockPlaceProtection(ctx, h.Symbol, h.Owned, stop, tp, price); err != nil {
				logf("re-placing protection for %s failed: %v", h.Symbol, err)
				if stockStopBelowBand(err) {
					at.stockNotifyBandHeld(h.Symbol, stop, err)
					continue
				}
				stockNotify("ALERT", at.name, fmt.Sprintf("<b>🚨 美股保护单缺失且补挂失败 %s</b>\n<i>%s</i>", notify.Escape(h.Symbol), notify.Escape(err.Error())))
				at.stockBoundFirstProtection(ctx, h, err, now, logf)
				continue
			}
			logf("protection for %s was missing — re-placed (stop %.4f)", h.Symbol, stop)
			stockNotify("ALERT", at.name, fmt.Sprintf("<b>⚠️ 美股保护单缺失，已按止损 %.4g 补挂 %s</b>", stop, notify.Escape(h.Symbol)))
		case h.ProtectionVerified && h.Stop > 0 && price > 0 && price <= h.Stop:
			at.stock.stopTicks[h.Symbol]++
			if at.stock.stopTicks[h.Symbol] >= stockStopFallbackTicks {
				at.stockFallbackSell(ctx, h, now, logf, "price below stop with the stop order still open")
			}
		default:
			at.stock.stopTicks[h.Symbol] = 0
		}
	}
	// A closed position ends its band episode; a later one re-alerts.
	for sym := range at.stock.bandHeld {
		if st.Holdings[sym] == nil {
			delete(at.stock.bandHeld, sym)
		}
	}
	if at.stock.tickCount%stockSnapshotEvery == 0 {
		at.saveStockEquity(now, st)
	}
}

// stockNotifyBandHeld alerts once per episode that the exchange refuses the
// stop (percent-price band) and the program holds it on the tick instead.
func (at *AutoTrader) stockNotifyBandHeld(sym string, stop float64, err error) {
	if at.stock.bandHeld[sym] {
		return
	}
	if at.stock.bandHeld == nil {
		at.stock.bandHeld = map[string]bool{}
	}
	at.stock.bandHeld[sym] = true
	stockNotify("ALERT", at.name, fmt.Sprintf("<b>⚠️ 美股止损超出交易所卖出价格带 %s</b>\n<i>止损 %.4g 低于交易所允许的卖出价下限，交易所止损单暂时无法挂出；程序每分钟按该止损监控，跌破即市价卖出，价格带允许时自动补挂。%s</i>",
		notify.Escape(sym), stop, notify.Escape(err.Error())))
}

// stockBoundFirstProtection bounds the retries of a NEW position's first
// protection (a buy fill with an unconfirmed protection intent): after
// stockFirstProtectionMaxAttempts failed placements the position is sold at
// market instead of staying naked indefinitely. Read failures do not count.
func (at *AutoTrader) stockBoundFirstProtection(ctx context.Context, h *stockHolding, placeErr error, now time.Time, logf func(string, ...interface{})) {
	if stockProtectionReadFailed(placeErr) {
		return
	}
	n, err := at.store.StockPaper().BumpProtectionIntent(at.id, h.Symbol)
	if err != nil || n < stockFirstProtectionMaxAttempts {
		return
	}
	logf("first protection of %s failed %d times — exiting the unprotected position", h.Symbol, n)
	at.stockFallbackSell(ctx, h, now, logf, fmt.Sprintf("protection could not be placed after %d attempts", n))
}

// stockFallbackSell is the program-side stop: sell the OWNED quantity at market.
func (at *AutoTrader) stockFallbackSell(ctx context.Context, h *stockHolding, now time.Time, logf func(string, ...interface{}), why string) {
	out, err := at.stockSellLive(ctx, h, h.Owned, true, "stop_fallback", now)
	if err != nil {
		logf("fallback sell of %s FAILED: %v", h.Symbol, err)
		stockNotify("ALERT", at.name, fmt.Sprintf("<b>🚨 美股止损兜底卖出失败 %s</b>\n<i>%s</i>", notify.Escape(h.Symbol), notify.Escape(err.Error())))
		return
	}
	if out.Qty == 0 && out.Closed {
		logf("fallback sell %s: %s — %s", h.Symbol, why, out.Note)
		stockNotify("ORDER", at.name, fmt.Sprintf("<b>🧹 美股零头持仓已注销 %s</b>\n<i>%s</i>", notify.Escape(h.Symbol), notify.Escape(out.Note)))
		return
	}
	logf("fallback sell %s: %s — sold %.6f at %.4f (pnl %.2f)", h.Symbol, why, out.Qty, out.Price, out.PnL)
	stockNotify("ALERT", at.name, fmt.Sprintf("<b>🛑 美股止损兜底市价卖出 %s</b>\n<i>%s；%.6g @ %.4g，盈亏 %.2f</i>",
		notify.Escape(h.Symbol), notify.Escape(why), out.Qty, out.Price, out.PnL))
}

// reconcileStockPendings books fills of resting limit entries (protecting the
// filled quantity), expires entries still resting at the regular close of
// the day they were placed (a stale GTC entry must not fill days later), and
// forgets terminal orders. The pending row is kept until a status read shows
// the order terminal, so a fill racing the cancel is still booked.
func (at *AutoTrader) reconcileStockPendings(ctx context.Context, now time.Time, logf func(string, ...interface{})) (map[string]string, error) {
	quarantined := map[string]string{}
	if len(at.stock.pendings) == 0 {
		return quarantined, nil
	}
	// Entry reconciliation uses balances to account for base-asset fees, and
	// may merge a new buy into the owned cost basis. Book protective exits
	// first, before either operation (the cycle calls this before gathering).
	orders, err := at.store.StockPaper().ListProtectionOrders(at.id, "")
	if err != nil {
		at.stockProtectionAlert("账户", "list_protection", err)
		return nil, err
	}
	checked := map[string]bool{}
	for _, o := range orders {
		if checked[o.Symbol] {
			continue
		}
		checked[o.Symbol] = true
		if _, err := at.stockCheckProtection(o.Symbol, now); err != nil {
			if stockProtectionReadFailed(err) {
				return nil, err
			}
			at.stockProtectionAlert(o.Symbol, "check_protection", err)
			quarantined[o.Symbol] = err.Error()
		}
	}
	for sym, p := range at.stock.pendings {
		if quarantined[sym] != "" {
			continue
		}
		status, err := at.stockTrader.GetOrderStatus(sym, p.OrderID)
		if err != nil {
			logf("resting entry %s order %s status: %v", sym, p.OrderID, err)
			continue
		}
		if _, err := at.stockBookPendingProgress(ctx, sym, p, status, now, logf); err != nil {
			logf("resting entry %s fill could not be booked: %v", sym, err)
			continue
		}
		switch strings.ToUpper(fmt.Sprint(status["status"])) {
		case "FILLED", "CANCELED", "CANCELLED", "EXPIRED", "REJECTED", "EXPIRED_IN_MATCH":
			at.dropPending(sym)
			continue
		}
		if expiry := stockPendingExpiry(p.PlacedAt); !now.Before(expiry) {
			if err := at.stockTrader.CancelOrder(sym, p.OrderID); err != nil {
				logf("resting entry %s order %s expired but cancel failed: %v", sym, p.OrderID, err)
				continue
			}
			logf("resting limit entry %s order %s expired at the %s ET regular close — cancelled", sym, p.OrderID, expiry.In(stockET).Format("01-02 15:04"))
			stockNotify("ORDER", at.name, fmt.Sprintf("<b>⌛ 美股限价入场单到期撤销 %s</b>\n<i>订单 %s 当日未成交</i>", notify.Escape(sym), notify.Escape(p.OrderID)))
		}
	}
	return quarantined, nil
}

// stockBookPendingProgress books the not-yet-booked part of a resting entry's
// CUMULATIVE executions (status is the exchange order status) and protects the
// total owned quantity. The increment is priced from the cumulative quote and
// fee DELTAS against the persisted watermark (the order's running average is
// not the price of the new shares), and the watermark is committed atomically
// with the position increment. booked reports whether anything was booked.
func (at *AutoTrader) stockBookPendingProgress(ctx context.Context, sym string, p *stockPending, status map[string]interface{}, now time.Time,
	logf func(string, ...interface{})) (booked bool, err error) {
	d, ok := stockPendingDelta(p.FilledQty, p.FilledQuote, p.FilledFee, status)
	if !ok {
		return false, nil
	}
	executed, inc, price, incFee, quote, fee := d.Executed, d.Inc, d.Price, d.IncFee, d.Quote, d.Fee
	net := at.stockNetReceived(sym, inc)
	lp := at.stock.lastProtect[sym]
	h := &stockHolding{Symbol: sym, Stop: lp.Stop, TakeProfit: lp.TakeProfit}
	next := *p
	next.FilledQty, next.FilledQuote, next.FilledFee = executed, quote, fee
	if _, err := at.stockBuyFilled(ctx, sym, inc, price, incFee, inc-net, p.OrderID, p.Stop, p.TakeProfit, h, now, logf, &next); err != nil {
		return false, err
	}
	*p = next
	logf("resting limit entry %s filled %.6f @ %.4f — booked and protected", sym, inc, price)
	stockNotify("ORDER", at.name, fmt.Sprintf("<b>📌 美股限价入场成交 %s</b>\n<i>%.6g @ %.4g，保护单已挂</i>", notify.Escape(sym), inc, price))
	return true, nil
}

// stockCancelPendingEntry cancels the symbol's resting limit entry, reads its
// FINAL executions, books them (a fill racing the cancel is still the program's
// own shares) and forgets the entry. A no-op when none rests; the entry is kept
// on any failure so the next pass retries.
func (at *AutoTrader) stockCancelPendingEntry(ctx context.Context, sym string, now time.Time) (booked bool, err error) {
	p := at.stock.pendings[sym]
	if p == nil {
		return false, nil
	}
	if err := at.stockTrader.CancelOrder(sym, p.OrderID); err != nil {
		return false, fmt.Errorf("cancel resting entry %s: %w", p.OrderID, err)
	}
	status, err := at.stockTrader.GetOrderStatus(sym, p.OrderID)
	if err != nil {
		return false, fmt.Errorf("resting entry %s status after cancel: %w", p.OrderID, err)
	}
	logf := func(format string, args ...interface{}) {
		logger.Infof("🇺🇸 [%s] %s", at.name, fmt.Sprintf(format, args...))
	}
	if booked, err = at.stockBookPendingProgress(ctx, sym, p, status, now, logf); err != nil {
		return booked, fmt.Errorf("book resting entry %s fills: %w", p.OrderID, err)
	}
	if !stockOrderTerminal(strings.ToUpper(fmt.Sprint(status["status"]))) {
		return booked, fmt.Errorf("resting entry %s still open after cancellation", p.OrderID)
	}
	at.dropPending(sym)
	return booked, nil
}

// stockCancelEntryAfterExit retires a resting entry once exchange protection
// has closed the position, so the entry cannot reopen it later.
func (at *AutoTrader) stockCancelEntryAfterExit(sym string, now time.Time) {
	if at.stock.pendings[sym] == nil || at.stockTrader == nil {
		return
	}
	if _, err := at.stockCancelPendingEntry(context.Background(), sym, now); err != nil {
		logger.Warnf("⚠️ [%s] %s was closed by its protection but the resting entry could not be cancelled: %v", at.name, sym, err)
		stockNotify("ALERT", at.name, fmt.Sprintf("美股 %s 已被保护单平仓，但限价入场余单撤销失败，可能重新买入：%s", notify.Escape(sym), notify.Escape(err.Error())))
	}
}

// stockPendingExpiry is the regular-session close of the first trading day
// whose close is after the placement instant: an entry placed during the
// regular session (or pre-market) expires at that day's close; one placed
// after hours or on a non-trading day lives through the next session.
func stockPendingExpiry(placed time.Time) time.Time {
	day := placed.In(stockET)
	for i := 0; i < 10; i++ {
		if _, closeAt, ok := usstock.SessionBounds(day.AddDate(0, 0, i)); ok && closeAt.After(placed) {
			return closeAt
		}
	}
	return placed.Add(24 * time.Hour)
}

// stockNetReceived caps a fill increment by the quantity that actually arrived
// in the account (base-asset commission lowers the received units).
func (at *AutoTrader) stockNetReceived(sym string, inc float64) float64 {
	return at.stockNetReceivedVia(at.stockTrader, sym, inc)
}

// stockNetReceivedVia is stockNetReceived reading the balance through exec.
func (at *AutoTrader) stockNetReceivedVia(exec types.SpotStockTrader, sym string, inc float64) float64 {
	poss, err := exec.GetPositions()
	if err != nil {
		return inc
	}
	balance := 0.0
	for _, p := range poss {
		if s, _ := p["symbol"].(string); s == sym {
			balance = numberOf(p, "positionAmt", "position_amt", "quantity")
		}
	}
	rows, _ := at.store.Position().StockOwnedRows(at.id, sym)
	owned, _, _, _ := sumRows(rows)
	if room := balance - owned; room > 0 && room < inc {
		return room
	}
	return inc
}
