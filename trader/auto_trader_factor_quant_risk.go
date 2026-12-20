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
	fqHaltDrawdown           = "drawdown"
	fqHaltDaily              = "daily"
	fqRiskFailAlertThreshold = 3
)

// fqCopyRiskState keeps the risk snapshot independent of rebalance markers.
// Readers use fq.mu, never the execution mutex, to copy these fields.
func fqCopyRiskState(dst, src *store.FactorQuantState) {
	dst.PeakEquity = src.PeakEquity
	dst.AppliedDDScale, dst.PendingDDScale, dst.DDTrimTargets = src.AppliedDDScale, src.PendingDDScale, src.DDTrimTargets
	dst.TakeProfitState = src.TakeProfitState
	dst.DayStartDate, dst.DayStartEquity = src.DayStartDate, src.DayStartEquity
	dst.HaltKind, dst.HaltDay = src.HaltKind, src.HaltDay
	dst.HaltReason, dst.HaltedAt = src.HaltReason, src.HaltedAt
	dst.WarnActive, dst.KillResetApplied = src.WarnActive, src.KillResetApplied
}

// fqSaveRisk remembers transitions before attempting SQL. A failed write must
// never reopen trading or re-anchor a baseline in this process.
func (at *AutoTrader) fqSaveRisk(state *store.FactorQuantState, save func(*store.FactorQuantStore) error) {
	at.fq.mu.Lock()
	at.fq.riskSet = true
	fqCopyRiskState(&at.fq.riskState, state)
	at.fq.mu.Unlock()
	if at.store != nil {
		if err := save(at.store.FactorQuant()); err != nil {
			logger.Errorf("❌ [%s] factor_quant 无法持久化组合风控状态：%v（本进程继续保持风控状态）", at.name, err)
		}
	}
}

func fqEquityLoss(equity, baseline float64) float64 {
	if baseline <= 0 {
		return 0
	}
	return (baseline - equity) / baseline
}

func fqClearHalt(state *store.FactorQuantState) {
	state.HaltKind, state.HaltDay, state.HaltReason, state.HaltedAt = "", "", "", 0
}

// factorQuantRiskCheck runs under executionMutex before any target/retry gate.
// ready=false skips the whole tick; halted=true allows only equity snapshots.
func (at *AutoTrader) factorQuantRiskCheck(broker fqBroker, now time.Time) (ready, halted bool) {
	_, ready, halted = at.factorQuantRiskCheckWithAccount(broker, now)
	return ready, halted
}

func (at *AutoTrader) factorQuantRiskCheckWithAccount(broker fqBroker, now time.Time) (acct *fqAccount, ready, halted bool) {
	acct, err := broker.Account()
	if err != nil {
		var streak int
		var shouldAlert bool
		at.fq.mu.Lock()
		at.fq.riskFailStreak++
		streak = at.fq.riskFailStreak
		if at.exchange != "paper" && streak >= fqRiskFailAlertThreshold && !at.fq.riskFailAlerted {
			at.fq.riskFailAlerted = true
			shouldAlert = true
		}
		at.fq.mu.Unlock()
		if shouldAlert {
			logger.Warnf("⚠️ [%s] factor_quant 实盘风控连续 %d 次读取账户失败（约 %d 分钟）：%v", at.name, streak, streak*5, err)
			notify.Notify("RISK", at.name, fmt.Sprintf("<b>⚠️ 因子量化实盘风控连续失败</b>\n已连续 %d 次读取实盘账户失败（约 %d 分钟），组合回撤/单日熔断巡检暂停，请检查代理或网络：%s", streak, streak*5, notify.Escape(err.Error())))
		}
		at.fqNote("risk_skip", fmt.Sprintf("组合风控读取账户失败，本轮跳过：%v", err))
		at.fqLogOnce(fmt.Sprintf("组合风控读取账户失败，本轮跳过：%v", err))
		return nil, false, false
	}
	if acct == nil || math.IsNaN(acct.Equity) || math.IsInf(acct.Equity, 0) {
		at.fqNote("risk_skip", "组合风控账户权益无效，本轮跳过")
		at.fqLogOnce("组合风控账户权益无效，本轮跳过")
		return nil, false, false
	}
	var wasAlerted bool
	at.fq.mu.Lock()
	if at.fq.riskFailStreak > 0 {
		wasAlerted = at.fq.riskFailAlerted
		at.fq.riskFailStreak = 0
		at.fq.riskFailAlerted = false
	}
	at.fq.currentTick.Equity = acct.Equity
	at.fq.mu.Unlock()
	// Seed live gross exposure and leverage-capped budget from the authoritative
	// account snapshot (using actual effective leverage, no silent 2x floor).
	// Do NOT blindly drop SubmitUnknown reservations on a bare account snapshot:
	// they must stay reserved until authoritative per-order reconciliation
	// confirms terminal status via ReleaseOnReconciled.
	if ledger := at.fqExposureLedger(); ledger != nil {
		ledger.SetBaseExposure(fqAccountExposure(acct))
		if keys := ledger.UncertainKeys(); len(keys) > 0 {
			logger.Warnf("⚠️ [%s] factor_quant 存在 %d 笔 SubmitUnknown 未决敞口预留（keys=%s，预留合计 %.2f），等待权威订单对账释放",
				at.name, len(keys), strings.Join(keys, ","), ledger.ReservedTotal())
		}
		fqCfg := at.config.StrategyConfig.FactorQuantConfig
		lev := float64(fqCfg.EffectiveLeverage())
		if lev < 1.0 {
			lev = 1.0
		}
		if acct.Equity > 0 {
			ledger.SetMaxBudget(acct.Equity * lev)
		}
	}
	if wasAlerted {
		logger.Infof("📐 [%s] factor_quant 实盘风控账户读取已恢复正常", at.name)
		notify.Notify("RISK", at.name, "<b>✅ 因子量化实盘风控巡检已恢复</b>\n账户读取恢复正常。")
	}
	state, err := at.fqState()
	if err != nil {
		at.fqNote("risk_skip", fmt.Sprintf("组合风控读取状态失败，本轮跳过：%v", err))
		at.fqLogOnce(fmt.Sprintf("组合风控读取状态失败，本轮跳过：%v", err))
		return nil, false, false
	}
	fq := at.config.StrategyConfig.FactorQuantConfig
	today := now.UTC().Format(factorDateFmt)
	if id := fq.KillResetID; id != "" && id != state.KillResetApplied {
		clearDrawdown := state.HaltKind == fqHaltDrawdown
		if clearDrawdown {
			fqClearHalt(state)
		}
		state.PeakEquity, state.WarnActive, state.KillResetApplied = acct.Equity, false, id
		at.fqSaveRisk(state, func(s *store.FactorQuantStore) error {
			return s.ApplyKillReset(at.id, id, acct.Equity, clearDrawdown)
		})
		at.fqRiskRecord(acct, "熔断已手动复位", now)
	}

	// A non-positive equity read or a position without a usable mark makes
	// equity unreliable: never let it ratchet the peak, re-anchor the day or
	// fire a liquidation. The rest of the tick (stale flatten) still runs.
	unreliable := ""
	if acct.Equity <= 0 {
		unreliable = fmt.Sprintf("权益 %.2f 不大于 0", acct.Equity)
	}
	for _, p := range acct.Positions {
		if unreliable == "" && !(p.Mark > 0) {
			unreliable = p.Symbol + " 无有效标记价格"
		}
	}
	if unreliable != "" {
		at.fqNote("risk_skip", "组合风控："+unreliable+"，本轮不评估熔断")
		at.fqLogOnce("组合风控：" + unreliable + "，本轮不评估熔断")
		if state.HaltKind != "" {
			at.factorQuantHaltFlatten(broker, acct, state, now)
			return acct, true, true
		}
		return acct, true, false
	}

	peak := state.PeakEquity
	if peak == 0 {
		peak = math.Max(at.initialBalance, acct.Equity)
		source, since := "initial", "none"
		if acct.Equity > at.initialBalance {
			source = "current"
		}
		if at.store != nil {
			if historical, start, qerr := at.store.Equity().FactorQuantPeakEquity(at.id); qerr == nil {
				if !start.IsZero() {
					since = start.Format(time.RFC3339Nano)
				}
				if historical > peak {
					peak, source = historical, "fq-history"
				}
			} else {
				logger.Warnf("⚠️ [%s] factor_quant 读取 fq 历史权益峰值失败，使用初始及当前权益：%v", at.name, qerr)
			}
		}
		logger.Infof("📐 [%s] factor_quant 权益峰值初始化 peak=%.2f source=%s at=%s fq_since=%s", at.name, peak, source, now.UTC().Format(time.RFC3339Nano), since)
	}
	peak = math.Max(peak, acct.Equity)
	if peak != state.PeakEquity {
		state.PeakEquity = peak
		at.fqSaveRisk(state, func(s *store.FactorQuantStore) error { return s.SetPeakEquity(at.id, peak) })
	}
	if state.DayStartDate != today {
		state.DayStartDate, state.DayStartEquity = today, acct.Equity
		at.fqSaveRisk(state, func(s *store.FactorQuantStore) error { return s.SetDayStart(at.id, today, acct.Equity) })
	}
	if state.HaltKind == fqHaltDaily && state.HaltDay < today {
		fqClearHalt(state)
		at.fqSaveRisk(state, func(s *store.FactorQuantStore) error { return s.SetHalt(at.id, "", "", "", 0) })
	}

	dd, dayLoss := fqEquityLoss(acct.Equity, peak), fqEquityLoss(acct.Equity, state.DayStartEquity)
	downScale := fqDrawdownScale(dd, fq)
	rebalScale := fqEffectiveDrawdownScale(dd, state.AppliedDDScale, fq)
	at.fq.mu.Lock()
	at.fq.ddScale = rebalScale
	at.fq.mu.Unlock()
	newHalt := false
	if cap := fq.EffectiveMaxDrawdownPct(); cap > 0 && dd >= cap && state.HaltKind != fqHaltDrawdown {
		state.HaltKind, state.HaltDay = fqHaltDrawdown, ""
		state.HaltReason = fmt.Sprintf("回撤熔断清仓：权益 %.2f，峰值 %.2f，回撤 %.2f%% ≥ 阈值 %.2f%%", acct.Equity, peak, dd*100, cap*100)
		newHalt = true
	} else if cap := fq.EffectiveDailyLossPct(); cap > 0 && dayLoss >= cap && state.HaltKind == "" {
		state.HaltKind, state.HaltDay = fqHaltDaily, today
		state.HaltReason = fmt.Sprintf("单日亏损熔断清仓：权益 %.2f，UTC 日初 %.2f，亏损 %.2f%% ≥ 阈值 %.2f%%", acct.Equity, state.DayStartEquity, dayLoss*100, cap*100)
		newHalt = true
	}
	if newHalt {
		state.HaltedAt = now.UTC().UnixMilli()
		at.fqSaveRisk(state, func(s *store.FactorQuantStore) error {
			return s.SetHalt(at.id, state.HaltKind, state.HaltDay, state.HaltReason, state.HaltedAt)
		})
		at.fqSetRetry("", 0)
		logger.Errorf("🚨 [%s] factor_quant %s", at.name, state.HaltReason)
		notify.Notify("RISK", at.name, "<b>🚨 因子量化组合熔断</b>\n"+notify.Escape(state.HaltReason))
	}
	if warn := fq.EffectiveDrawdownWarnPct(); warn > 0 {
		if dd >= warn && !state.WarnActive {
			state.WarnActive = true
			at.fqSaveRisk(state, func(s *store.FactorQuantStore) error { return s.SetWarnActive(at.id, true) })
			reason := fmt.Sprintf("组合回撤预警：权益 %.2f，峰值 %.2f，回撤 %.2f%% ≥ 阈值 %.2f%%", acct.Equity, peak, dd*100, warn*100)
			at.fqRiskRecord(acct, reason, now)
			logger.Warnf("⚠️ [%s] factor_quant %s", at.name, reason)
			notify.Notify("RISK", at.name, "<b>⚠️ 因子量化回撤预警</b>\n"+notify.Escape(reason))
		} else if dd < warn/2 && state.WarnActive {
			state.WarnActive = false
			at.fqSaveRisk(state, func(s *store.FactorQuantStore) error { return s.SetWarnActive(at.id, false) })
		}
	}
	if state.HaltKind != "" {
		// Also clear a retry restored from a partial durable write or a restart.
		if state.RetryAsOf != "" && !newHalt {
			at.fqSetRetry("", 0)
		}
		at.factorQuantHaltFlatten(broker, acct, state, now)
		return acct, true, true
	}
	ok, trimmed := at.fqApplyDrawdownTrimAt(broker, acct, state, downScale, rebalScale, dd, now)
	if !ok {
		return acct, false, false
	}
	if trimmed {
		fresh, rerr := broker.Account()
		if rerr != nil || fresh == nil {
			logger.Warnf("⚠️ [%s] factor_quant 回撤缩仓后刷新账户快照失败，本轮跳过止盈检查（避免按缩仓前持仓数量下单）：%v", at.name, rerr)
			return nil, true, false
		}
		acct = fresh
		if ledger := at.fqExposureLedger(); ledger != nil {
			ledger.SetBaseExposure(fqAccountExposure(fresh))
			if fresh.Equity > 0 && !math.IsNaN(fresh.Equity) && !math.IsInf(fresh.Equity, 0) {
				lev := float64(fq.EffectiveLeverage())
				if lev < 1.0 {
					lev = 1.0
				}
				ledger.SetMaxBudget(fresh.Equity * lev)
			}
		}
	}
	return acct, true, false
}

func fqAccountExposure(acct *fqAccount) float64 {
	if acct == nil {
		return 0
	}
	if acct.Exposure > 0 && !math.IsNaN(acct.Exposure) && !math.IsInf(acct.Exposure, 0) {
		return acct.Exposure
	}
	sum := 0.0
	for _, p := range acct.Positions {
		if p.Qty > 0 && p.Mark > 0 && !math.IsNaN(p.Qty) && !math.IsNaN(p.Mark) {
			sum += p.Qty * p.Mark
		}
	}
	return sum
}

// fqDrawdownScale computes the tiered portfolio drawdown multiplier applied to
// CapitalFraction before the hard drawdown breaker triggers:
//   - dd < 10%: 1.00
//   - 10% <= dd < 15%: 0.70
//   - 15% <= dd < 20%: 0.40
//   - dd >= 20%: 0.25
func fqDrawdownScale(dd float64, fq *store.FactorQuantConfig) float64 {
	if fq == nil || !fq.EffectiveDrawdownScale() || fq.EffectiveMaxDrawdownPct() <= 0 {
		return 1.0
	}
	switch {
	case dd >= 0.20:
		return 0.25
	case dd >= 0.15:
		return 0.40
	case dd >= 0.10:
		return 0.70
	default:
		return 1.0
	}
}

// fqEffectiveDrawdownScale adds 5pp recovery hysteresis above the step-down tiers
// so oscillation around 10%/15%/20% does not bounce rolling/rebalance budgets.
func fqEffectiveDrawdownScale(dd, prevApplied float64, fq *store.FactorQuantConfig) float64 {
	if fq == nil || !fq.EffectiveDrawdownScale() || fq.EffectiveMaxDrawdownPct() <= 0 {
		return 1.0
	}
	down := fqDrawdownScale(dd, fq)
	if prevApplied <= 0 || prevApplied >= 1.0 || down < prevApplied {
		return down
	}
	up := prevApplied
	switch {
	case dd < 0.05:
		up = 1.0
	case dd < 0.10 && up < 0.70:
		up = 0.70
	case dd < 0.15 && up < 0.40:
		up = 0.40
	}
	return up
}

func (at *AutoTrader) fqRiskRecord(acct *fqAccount, reason string, now time.Time) {
	at.saveFactorQuantRecord(&store.DecisionRecord{Timestamp: now.UTC(), Success: true, CoTTrace: "因子量化 · " + reason,
		ExecutionLog: []string{"[factor_quant] " + reason}, AccountState: fqAccountSnapshot(acct, at.initialBalance), Positions: fqPositionSnapshots(acct)})
}

// factorQuantHaltFlatten reuses stale-flatten execution, including full-close
// stop cancellation. No last_as_of means these holdings are not strategy-owned.
func (at *AutoTrader) factorQuantHaltFlatten(broker fqBroker, acct *fqAccount, state *store.FactorQuantState, now time.Time) {
	at.fqNote("halted", fmt.Sprintf("风控停机 [%s]：%s", state.HaltKind, state.HaltReason))
	fq := at.config.StrategyConfig.FactorQuantConfig
	synthetic := &quantTargets{Version: quantTargetsVersion, Market: fq.Market, Status: quantStatusOK,
		AsOf: state.LastAsOf, Horizon: fq.EffectiveHorizon(), Rule: quantRule{Name: state.LastRule}, Weights: map[string]float64{}}
	rep := &fqRebalanceReport{Targets: synthetic, Before: acct, After: acct}
	if state.LastAsOf != "" && len(acct.Positions) > 0 {
		planCfg := fqResolvedPlanConfig(fq)
		planCfg.Flatten = true
		rep = fqRunRebalance(broker, synthetic, planCfg)
	}
	if len(rep.Warnings) > 0 {
		at.fqNote("halted", rep.withWarnings(fmt.Sprintf("风控停机 [%s]：%s", state.HaltKind, state.HaltReason)))
	}
	complete := rep.Err == nil && rep.failedCount() == 0 && rep.After != nil && (state.LastAsOf == "" || len(rep.After.Positions) == 0)
	key := fmt.Sprintf("halt|%s|%d", state.HaltKind, state.HaltedAt)
	reason := state.HaltReason
	if complete {
		key += "|complete"
		reason += "；自有持仓清仓完成，保持熔断"
	} else {
		reason += "；清仓未完成，下个周期继续清仓"
		logger.Errorf("🚨 [%s] factor_quant %s：%d 笔失败，中止=%v", at.name, reason, rep.failedCount(), rep.Err)
	}
	if !at.fqSkipSeen(key) {
		rec := fqBuildRecord(rep, fqDecision{Code: "halt", Horizon: synthetic.Horizon, Reason: reason}, fq, at.initialBalance, now)
		if !complete && rec.Success {
			rec.Success, rec.ErrorMessage = false, "清仓未完成或无法确认清仓结果"
		}
		at.saveFactorQuantRecord(rec)
	}
}

// fqApplyDrawdownTrim keeps backward compatibility for unit tests calling the 4-arg entry.
func (at *AutoTrader) fqApplyDrawdownTrim(broker fqBroker, acct *fqAccount, state *store.FactorQuantState, scale float64) bool {
	ok, _ := at.fqApplyDrawdownTrimAt(broker, acct, state, scale, scale, 0, at.fqClock())
	return ok
}

// Absolute ceilings make retries idempotent after partial fills and restarts.
// AppliedDDScale is strictly non-increasing while positions remain open between
// scheduled rebalances so minor equity oscillations around 10%/15%/20% never
// compound-divide un-rebought holdings multiple times.
// trimmed is true when at least one reduce order returned OK or Uncertain.
func (at *AutoTrader) fqApplyDrawdownTrimAt(broker fqBroker, acct *fqAccount, state *store.FactorQuantState, downScale, recoverScale, dd float64, now time.Time) (ok bool, trimmed bool) {
	fq := at.config.StrategyConfig.FactorQuantConfig
	applied := state.AppliedDDScale
	if applied <= 0 {
		applied = 1
	}
	ceilings := map[string]float64{}
	if state.DDTrimTargets != "" {
		if err := json.Unmarshal([]byte(state.DDTrimTargets), &ceilings); err != nil {
			return false, false
		}
	}
	save := func() bool {
		at.fq.mu.Lock()
		at.fq.riskSet = true
		fqCopyRiskState(&at.fq.riskState, state)
		at.fq.mu.Unlock()
		if at.store != nil {
			return at.store.FactorQuant().SetDrawdownTrim(at.id, state.AppliedDDScale, state.PendingDDScale, state.DDTrimTargets) == nil
		}
		return true
	}
	if state.RetryAsOf != "" && state.RetryAsOf == state.LastAsOf && state.PendingDDScale == 0 {
		// Partial rebalance retry pending: let factorQuantRetry settle and anchor AppliedDDScale before new trims.
		return true, false
	}
	if downScale < applied && (state.PendingDDScale == 0 || downScale < state.PendingDDScale) && state.LastAsOf != "" {
		previous := applied
		if state.PendingDDScale > 0 {
			previous = state.PendingDDScale
		}
		gross := 0.0
		for _, p := range acct.Positions {
			gross += p.Qty * p.Mark
		}
		baseCF := fqResolvedPlanConfig(fq).CapitalFraction
		budget := acct.Equity * baseCF * downScale
		ratio := downScale / previous
		if gross > 0 {
			ratio = math.Min(ratio, budget/gross)
		}
		for _, p := range acct.Positions {
			key := p.Symbol + ":" + p.Side
			target := p.Qty * ratio
			if old, ok := ceilings[key]; ok {
				target = math.Min(p.Qty, old) * ratio
			}
			ceilings[key] = target
		}
		data, _ := json.Marshal(ceilings)
		state.DDTrimTargets = string(data)
		state.PendingDDScale = downScale
		if !save() {
			return false, false
		}
	}
	if state.PendingDDScale > 0 {
		if !save() {
			return false, false
		}
		trimTargetScale := state.PendingDDScale
		complete := true
		ceilingsUpdated := false
		var results []fqResult
		for _, p := range acct.Positions {
			key := p.Symbol + ":" + p.Side
			target, ok := ceilings[key]
			if !ok || p.Qty <= target+1e-10 {
				continue
			}
			qty, err := broker.FormatQty(p.Symbol, p.Qty-target, p.Mark)
			if err != nil {
				complete = false
				continue
			}
			if qty <= 0 {
				// Remaining trim delta is below venue lot/min-notional floor;
				// treat this leg as un-trimmable dust instead of deadlocking forever.
				ceilings[key] = p.Qty
				ceilingsUpdated = true
				continue
			}
			res := broker.Place(fqOrder{
				Symbol: p.Symbol, Side: p.Side, Kind: fqKindReduce, Qty: qty, Price: p.Mark, Notional: qty * p.Mark,
				Reason: fmt.Sprintf("回撤 %.1f%% 阶梯缩仓至 %.0f%%", dd*100, trimTargetScale*100),
			})
			results = append(results, res)
			if res.OK || res.Uncertain {
				trimmed = true
			}
			if res.failed() {
				complete = false
			} else if p.Qty-qty > target {
				ceilings[key] = p.Qty - qty
				ceilingsUpdated = true
			}
		}
		if len(results) > 0 && at.store != nil {
			at.saveFactorQuantRecord(fqBuildDrawdownTrimRecord(acct, results, fq, at.initialBalance, dd, applied, trimTargetScale, complete, now))
		}
		if ceilingsUpdated {
			data, _ := json.Marshal(ceilings)
			state.DDTrimTargets = string(data)
			_ = save()
		}
		if !complete {
			return false, trimmed
		}
		state.AppliedDDScale = trimTargetScale
		state.PendingDDScale = 0
		state.DDTrimTargets = ""
		return save(), trimmed
	}
	// Never raise AppliedDDScale between scheduled rebalances while positions are held,
	// because positions were not re-bought and raising the baseline would double-trim on
	// the next dip across the boundary. Only initialize unset state or reset when flat.
	if state.AppliedDDScale <= 0 {
		state.AppliedDDScale = 1
		return save(), false
	}
	if len(acct.Positions) == 0 && recoverScale > applied {
		state.AppliedDDScale = recoverScale
		return save(), false
	}
	return true, false
}

func (at *AutoTrader) fqAnchorRebalanceDDScale(state *store.FactorQuantState) {
	at.fq.mu.Lock()
	rebalScale := at.fq.ddScale
	at.fq.mu.Unlock()
	if rebalScale <= 0 {
		rebalScale = 1.0
	}
	state.AppliedDDScale, state.PendingDDScale, state.DDTrimTargets = rebalScale, 0, ""
	at.fqSaveRisk(state, func(s *store.FactorQuantStore) error {
		return s.SetDrawdownTrim(at.id, rebalScale, 0, "")
	})
}

func fqBuildDrawdownTrimRecord(acct *fqAccount, results []fqResult, fq *store.FactorQuantConfig, initial, dd, fromScale, toScale float64, complete bool, now time.Time) *store.DecisionRecord {
	rec := &store.DecisionRecord{
		Timestamp:    now.UTC(),
		Success:      complete,
		AccountState: fqAccountSnapshot(acct, initial),
		Positions:    fqPositionSnapshots(acct),
	}
	var sb strings.Builder
	header := fmt.Sprintf("回撤阶梯缩仓（回撤 %.2f%%：目标敞口 %.0f%% → %.0f%%）", dd*100, fromScale*100, toScale*100)
	sb.WriteString("因子量化 · " + header + "\n")
	rec.ExecutionLog = append(rec.ExecutionLog, "[factor_quant] "+header)
	var failed int
	for i, r := range results {
		o := r.Order
		status := "成功"
		if !r.OK {
			failed++
			status = "失败：" + r.Err
		} else if r.StopErr != "" {
			status = "成交但止损调整失败：" + r.StopErr
		}
		line := fmt.Sprintf("%d. %s %s 数量=%.8g 价格≈%.6g 名义≈%.2f → %s", i+1, o.Action(), o.Symbol, o.Qty, o.Price, o.Notional, status)
		sb.WriteString(line + "\n")
		rec.ExecutionLog = append(rec.ExecutionLog, "[factor_quant] "+line)
		rec.Decisions = append(rec.Decisions, store.DecisionAction{
			Action: o.Action(), Symbol: o.Symbol, Quantity: o.Qty, Leverage: fqLeverageOf(fq), Price: o.Price,
			Reasoning: o.Reason, EntryOrderID: r.OrderID, Timestamp: now.UTC(), Success: r.OK && r.StopErr == "",
			Error: strings.TrimSpace(r.Err + " " + r.StopErr),
		})
		rec.CandidateCoins = append(rec.CandidateCoins, o.Symbol)
	}
	if failed > 0 {
		rec.ErrorMessage = fmt.Sprintf("%d 笔回撤缩仓订单失败", failed)
	}
	rec.CoTTrace = sb.String()
	return rec
}
