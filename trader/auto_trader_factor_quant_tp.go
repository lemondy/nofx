package trader

import (
	"encoding/json"
	"fmt"
	"math"
	"strings"
	"time"

	"nofx/logger"
	"nofx/store"
	notify "nofx/telegram/notify"
)

const (
	fqTPStageNone = 0
	fqTPStageHalf = 1 // >= 100% ROE: 50% closed once for this rebalance cycle
	fqTPStageFull = 2 // >= 200% ROE: 100% closed for this rebalance cycle
)

// fqTPState persists per-position tiered take-profit progress scoped to one
// rebalance cycle (AsOf). When a new rebalance cycle starts, it resets.
type fqTPState struct {
	AsOf  string         `json:"as_of"`
	Stage map[string]int `json:"stage"`
}

func fqTPKey(symbol, side string) string {
	return symbol + ":" + side
}

func fqTPLockSkipReason(stage int, isOpen bool) string {
	if stage >= fqTPStageFull {
		return "本轮已达200%止盈清仓，锁盈不重开"
	}
	if isOpen {
		return "本轮已达100%分批止盈50%，锁盈不重开"
	}
	return "本轮已达100%分批止盈50%，锁盈不回补"
}

func fqParseTPState(raw, asOf string) fqTPState {
	out := fqTPState{AsOf: asOf, Stage: map[string]int{}}
	raw = strings.TrimSpace(raw)
	if raw == "" {
		return out
	}
	var parsed fqTPState
	if err := json.Unmarshal([]byte(raw), &parsed); err != nil {
		return out
	}
	if parsed.AsOf != asOf {
		return out
	}
	if parsed.Stage != nil {
		out.Stage = parsed.Stage
	}
	return out
}

func fqEncodeTPState(st fqTPState) string {
	if len(st.Stage) == 0 {
		return ""
	}
	b, err := json.Marshal(st)
	if err != nil {
		return ""
	}
	return string(b)
}

// fqPositionROE returns the entry-margin ROE fraction (e.g. 1.0 == +100% ROE)
// uniformly for futures/perps and paper positions:
//   - long:  ((mark - entry) / entry) * leverage
//   - short: ((entry - mark) / entry) * leverage
//
// Using entry margin avoids the mark-margin ceiling on long futures where
// ((mark - entry) / mark) * lev can never reach lev even as mark -> infinity.
func fqPositionROE(pos fqPosition, fallbackLev int, _ bool) float64 {
	if pos.Entry <= 0 || pos.Mark <= 0 || math.IsNaN(pos.Entry) || math.IsNaN(pos.Mark) || math.IsInf(pos.Entry, 0) || math.IsInf(pos.Mark, 0) {
		return 0
	}
	lev := pos.Leverage
	if lev <= 0 {
		lev = float64(fallbackLev)
	}
	if lev <= 0 {
		lev = 1
	}
	if pos.Side == fqSideShort {
		return ((pos.Entry - pos.Mark) / pos.Entry) * lev
	}
	return ((pos.Mark - pos.Entry) / pos.Entry) * lev
}

type fqReduceQtyFormatter interface {
	FormatReduceQty(symbol string, qty float64) (float64, error)
}

func fqFormatReduceQty(broker fqBroker, symbol string, qty, price float64) (float64, error) {
	if rf, ok := broker.(fqReduceQtyFormatter); ok {
		return rf.FormatReduceQty(symbol, qty)
	}
	return broker.FormatQty(symbol, qty, price)
}

func (at *AutoTrader) fqCurrentTPLocked(state *store.FactorQuantState) map[string]int {
	if state == nil || state.TakeProfitState == "" {
		return nil
	}
	st := fqParseTPState(state.TakeProfitState, state.LastAsOf)
	if len(st.Stage) == 0 {
		return nil
	}
	return st.Stage
}

func (at *AutoTrader) fqSaveTPState(state *store.FactorQuantState, tp fqTPState) {
	encoded := fqEncodeTPState(tp)
	if state != nil {
		state.TakeProfitState = encoded
	}
	at.fqSaveRisk(state, func(s *store.FactorQuantStore) error {
		return s.SetTakeProfitState(at.id, encoded)
	})
}

func (at *AutoTrader) fqClearTPState(state *store.FactorQuantState) {
	if state == nil && at.store == nil {
		return
	}
	if state != nil && state.TakeProfitState == "" {
		return
	}
	if state != nil {
		state.TakeProfitState = ""
	}
	at.fqSaveRisk(state, func(s *store.FactorQuantStore) error {
		return s.SetTakeProfitState(at.id, "")
	})
}

// factorQuantTakeProfitCheck enforces opt-in tiered single-position entry-margin
// ROE take-profit across factor_quant traders (live & paper, US/crypto/HK).
// Defaults are 0 (OFF) unless explicitly configured:
//   - TakeProfitHalfROEPct > 0 && ROE >= half: close 50% once per cycle.
//   - TakeProfitFullROEPct > 0 && ROE >= full: close 100% for the rest of the cycle.
func (at *AutoTrader) factorQuantTakeProfitCheck(broker fqBroker, now time.Time) {
	at.factorQuantTakeProfitCheckWithAccount(broker, nil, now)
}

func (at *AutoTrader) factorQuantTakeProfitCheckWithAccount(broker fqBroker, acct *fqAccount, now time.Time) {
	if !at.IsFactorQuantStrategy() {
		return
	}
	fq := at.config.StrategyConfig.FactorQuantConfig
	halfROE := fq.EffectiveTakeProfitHalfROEPct()
	fullROE := fq.EffectiveTakeProfitFullROEPct()
	if halfROE <= 0 && fullROE <= 0 {
		return
	}
	if fq.IsUS() && fqUSWindowBlocked(fq, now) {
		return
	}
	state, err := at.fqState()
	if err != nil {
		return
	}
	// Never touch unmanaged positions on a live trader before its first rebalance.
	if fq.AllowLive && state.LastAsOf == "" {
		return
	}
	if acct == nil {
		acct, err = broker.Account()
		if err != nil || acct == nil {
			return
		}
	}
	if len(acct.Positions) == 0 {
		return
	}

	fallbackLev := fq.EffectiveLeverage()
	_, isStockPaper := broker.(*fqStockBroker)
	if isStockPaper {
		fallbackLev = 1
	}

	tp := fqParseTPState(state.TakeProfitState, state.LastAsOf)
	needStopRefresh := false
	var results []fqResult
	var logLines []string

	for _, pos := range acct.Positions {
		if pos.Qty <= 0 || pos.Entry <= 0 || pos.Mark <= 0 {
			continue
		}
		roe := fqPositionROE(pos, fallbackLev, isStockPaper)
		key := fqTPKey(pos.Symbol, pos.Side)
		stage := tp.Stage[key]

		if fullROE > 0 && roe >= fullROE && stage < fqTPStageFull {
			reason := fmt.Sprintf("达到二级止盈（ROE %.1f%% ≥ %.0f%%），全部清仓", roe*100, fullROE*100)
			order := fqOrder{
				Symbol:   pos.Symbol,
				Kind:     fqKindClose,
				Side:     pos.Side,
				Qty:      pos.Qty,
				CloseAll: true,
				Price:    pos.Mark,
				Notional: pos.Qty * pos.Mark,
				Reason:   reason,
			}
			res := broker.Place(order)
			results = append(results, res)
			if res.OK || res.Uncertain {
				// Lock and persist immediately so a later failure/crash/unknown
				// submission cannot re-close this position on the next tick.
				tp.Stage[key] = fqTPStageFull
				at.fqSaveTPState(state, tp)
				if res.OK {
					at.fqClearPeakMark(pos.Symbol, pos.Side)
					msg := fmt.Sprintf("🎯 止盈清仓 100%%（%s）%s qty=%.6g @ %.6g（ROE +%.1f%%）",
						fqStopSideLabel(pos.Side), pos.Symbol, pos.Qty, pos.Mark, roe*100)
					logLines = append(logLines, msg)
					logger.Infof("📐 [%s] factor_quant %s", at.name, msg)
					notify.Notify("TRADE", at.name, "<b>🎯 因子量化止盈清仓 (200%)</b>\n"+notify.Escape(msg))
				} else {
					msg := fmt.Sprintf("⚠️ 止盈清仓 100%%（%s）%s 提交结果未知（待对账确认，已锁定本轮止盈阶段避免重复下单，ROE +%.1f%%）：%s",
						fqStopSideLabel(pos.Side), pos.Symbol, roe*100, res.Err)
					logLines = append(logLines, msg)
					logger.Warnf("⚠️ [%s] factor_quant %s", at.name, msg)
					notify.Notify("RISK", at.name, "<b>⚠️ 因子量化止盈清仓结果待确认</b>\n"+notify.Escape(msg))
				}
			} else {
				msg := fmt.Sprintf("⚠️ 止盈清仓 100%%（%s）%s 失败（ROE +%.1f%%）：%s",
					fqStopSideLabel(pos.Side), pos.Symbol, roe*100, res.Err)
				logLines = append(logLines, msg)
				logger.Warnf("⚠️ [%s] factor_quant %s", at.name, msg)
			}
			continue
		}

		if halfROE > 0 && roe >= halfROE && stage < fqTPStageHalf {
			halfQty, ferr := fqFormatReduceQty(broker, pos.Symbol, pos.Qty*0.5, pos.Mark)
			if ferr != nil {
				logger.Warnf("⚠️ [%s] factor_quant 分批止盈 50%% 数量取整失败（%s）%s：%v", at.name, fqStopSideLabel(pos.Side), pos.Symbol, ferr)
				continue
			}
			if halfQty <= 0 || halfQty >= pos.Qty {
				logger.Warnf("⚠️ [%s] factor_quant 分批止盈 50%% 跳过（%s）%s：当前 qty=%.6g 无法按最小步长拆半（halfQty=%.6g, ROE +%.1f%%）",
					at.name, fqStopSideLabel(pos.Side), pos.Symbol, pos.Qty, halfQty, roe*100)
				continue
			}
			reason := fmt.Sprintf("达到一级止盈（ROE %.1f%% ≥ %.0f%%），平仓50%%", roe*100, halfROE*100)
			order := fqOrder{
				Symbol:   pos.Symbol,
				Kind:     fqKindReduce,
				Side:     pos.Side,
				Qty:      halfQty,
				CloseAll: false,
				Price:    pos.Mark,
				Notional: halfQty * pos.Mark,
				Reason:   reason,
			}
			res := broker.Place(order)
			results = append(results, res)
			if res.OK || res.Uncertain {
				// Lock and persist immediately so ErrSubmitUnknown or a later crash
				// cannot double-close 50% -> 25% on the next tick.
				tp.Stage[key] = fqTPStageHalf
				at.fqSaveTPState(state, tp)
				needStopRefresh = true
				if res.OK {
					msg := fmt.Sprintf("🎯 分批止盈 50%%（%s）%s qty=%.6g/%.6g @ %.6g（ROE +%.1f%%）",
						fqStopSideLabel(pos.Side), pos.Symbol, halfQty, pos.Qty, pos.Mark, roe*100)
					logLines = append(logLines, msg)
					logger.Infof("📐 [%s] factor_quant %s", at.name, msg)
					notify.Notify("TRADE", at.name, "<b>🎯 因子量化分批止盈 (100%→减半)</b>\n"+notify.Escape(msg))
				} else {
					msg := fmt.Sprintf("⚠️ 分批止盈 50%%（%s）%s 提交结果未知（待对账确认，已锁定本轮止盈阶段避免重复减半，ROE +%.1f%%）：%s",
						fqStopSideLabel(pos.Side), pos.Symbol, roe*100, res.Err)
					logLines = append(logLines, msg)
					logger.Warnf("⚠️ [%s] factor_quant %s", at.name, msg)
					notify.Notify("RISK", at.name, "<b>⚠️ 因子量化分批止盈结果待确认</b>\n"+notify.Escape(msg))
				}
			} else {
				msg := fmt.Sprintf("⚠️ 分批止盈 50%%（%s）%s 失败（ROE +%.1f%%）：%s",
					fqStopSideLabel(pos.Side), pos.Symbol, roe*100, res.Err)
				logLines = append(logLines, msg)
				logger.Warnf("⚠️ [%s] factor_quant %s", at.name, msg)
			}
		}
	}

	if needStopRefresh {
		at.factorQuantEnsureStops(broker)
	}
	if len(results) > 0 {
		at.fqInvalidateUIAccountCache()
		after, aerr := broker.Account()
		if aerr != nil || after == nil {
			after = acct
		}
		at.fqSaveTakeProfitRecord(after, results, logLines, now)
	}
}

func (at *AutoTrader) fqSaveTakeProfitRecord(acct *fqAccount, results []fqResult, logLines []string, now time.Time) {
	actions := make([]store.DecisionAction, 0, len(results))
	allOK := true
	for _, r := range results {
		if !r.OK {
			allOK = false
		}
		price := r.FillPrice
		if price <= 0 {
			price = r.Order.Price
		}
		qty := r.FillQty
		if qty <= 0 {
			qty = r.Order.Qty
		}
		actions = append(actions, store.DecisionAction{
			Action:       r.Order.Action(),
			Symbol:       r.Order.Symbol,
			Quantity:     qty,
			Price:        price,
			EntryOrderID: r.OrderID,
			Reasoning:    r.Order.Reason,
			Timestamp:    now.UTC(),
			Success:      r.OK,
			Error:        r.Err,
		})
	}
	execLog := make([]string, 0, len(logLines)+1)
	execLog = append(execLog, fmt.Sprintf("[factor_quant] 分批止盈检查：执行 %d 笔", len(results)))
	for _, line := range logLines {
		execLog = append(execLog, "[factor_quant] "+line)
	}
	rec := &store.DecisionRecord{
		Timestamp:    now.UTC(),
		Success:      allOK,
		AccountState: fqAccountSnapshot(acct, at.initialBalance),
		Positions:    fqPositionSnapshots(acct),
		Decisions:    actions,
		ExecutionLog: execLog,
	}
	at.saveFactorQuantRecord(rec)
}
