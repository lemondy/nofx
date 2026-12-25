package trader

import (
	"fmt"
	"math"
	"sort"
	"strings"
	"time"

	"nofx/market/usstock"
	"nofx/store"
)

// factor_quant (design 2026-11-01): the pure parts — the rebalance decision
// and the order planner. No I/O, no clocks: everything is a parameter so the
// rules are unit-testable.

const (
	fqUSLiveOpenBuffer  = 15 * time.Minute
	fqUSLiveCloseBuffer = 15 * time.Minute
)

// Decision codes (also used as skip-record keys).
const (
	fqCodeRebalance      = "rebalance"
	fqCodeStatus         = "status"
	fqCodeInvalid        = "invalid"
	fqCodeStale          = "stale"
	fqCodeHorizon        = "horizon"
	fqCodeTooSoon        = "too_soon"
	fqCodeUnmanaged      = "unmanaged_positions"
	fqCodeRetryExhausted = "retry_exhausted"
	fqCodeShortDisabled  = "short_disabled"
	fqCodeWeekend        = "weekend"
)

// fqDecision is the outcome of the rebalance gate.
type fqDecision struct {
	Rebalance bool
	Code      string
	Reason    string
	Horizon   int // effective horizon in days (config, or the file's when the config follows it)
}

// noisy reports whether a non-rebalance outcome deserves a decision record
// (too_soon is the normal state between rebalances and is only logged).
func (d fqDecision) noisy() bool { return !d.Rebalance && d.Code != fqCodeTooSoon }

// fqUTCDate truncates t to its UTC calendar day.
func fqUTCDate(t time.Time) time.Time {
	y, m, d := t.UTC().Date()
	return time.Date(y, m, d, 0, 0, 0, 0, time.UTC)
}

func fqDaysBetween(from, to time.Time) int {
	return int(math.Round(fqUTCDate(to).Sub(fqUTCDate(from)).Hours() / 24))
}

// fqShouldRebalance decides whether the targets t may be traded now.
//
//	lastAsOf       as_of of the last rebalance attempt ("" = never rebalanced)
//	hasPositions   the strategy currently holds positions
func fqShouldRebalance(t *quantTargets, cfg *store.FactorQuantConfig, lastAsOf string, hasPositions bool, now time.Time) fqDecision {
	return fqShouldRebalanceWithRunID(t, cfg, lastAsOf, "", hasPositions, now)
}

// fqShouldRebalanceWithRunID extends fqShouldRebalance with optional intraday
// run_id gating when cfg.RebalanceOnRunID is enabled.
func fqShouldRebalanceWithRunID(t *quantTargets, cfg *store.FactorQuantConfig, lastAsOf, lastRunID string, hasPositions bool, now time.Time) fqDecision {
	if t == nil {
		return fqDecision{Code: fqCodeInvalid, Reason: "没有可用的目标文件"}
	}
	if t.Status != quantStatusOK {
		reason := fmt.Sprintf("目标状态为 %s，不调仓（保持现状、不开新仓）", t.Status)
		if r := t.reasonText(); r != "" {
			reason += "：" + r
		}
		return fqDecision{Code: fqCodeStatus, Reason: reason}
	}
	if t.asOfDate.IsZero() {
		return fqDecision{Code: fqCodeInvalid, Reason: "status=ok 但缺少 as_of"}
	}
	if (cfg.IsUS() && !cfg.AllowLive && cfg.EffectiveUSShortMode() != "paper") || cfg.IsCrossAsset() {
		for _, w := range t.Weights {
			if w < 0 {
				return fqDecision{Code: fqCodeShortDisabled, Reason: "模拟做空开关未开启（跨资产仅做多），目标含负权重，整次跳过调仓（保持现有持仓）"}
			}
		}
	}
	horizon := cfg.EffectiveHorizon()
	if horizon > 0 && t.Horizon != horizon {
		return fqDecision{Code: fqCodeHorizon, Horizon: horizon,
			Reason: fmt.Sprintf("目标 horizon=%d 与策略配置 horizon=%d 不一致，不调仓", t.Horizon, horizon)}
	}
	if horizon <= 0 {
		horizon = t.Horizon // us: the config follows the file
	}
	if horizon <= 0 {
		return fqDecision{Code: fqCodeInvalid, Reason: fmt.Sprintf("目标 horizon=%d 无效", t.Horizon)}
	}
	age := fqDaysBetween(t.asOfDate, now)
	if age < 0 {
		return fqDecision{Code: fqCodeInvalid, Horizon: horizon, Reason: fmt.Sprintf("as_of=%s 在未来（今天 UTC %s）", t.AsOf, fqUTCDate(now).Format(factorDateFmt))}
	}
	if maxStale := cfg.EffectiveMaxStaleDays(t.Horizon); age > maxStale {
		return fqDecision{Code: fqCodeStale, Horizon: horizon,
			Reason: fmt.Sprintf("目标 as_of=%s 已落后 %d 天，超过 max_stale_days=%d，不调仓（请检查因子挖掘任务）", t.AsOf, age, maxStale)}
	}
	if lastAsOf == "" {
		if hasPositions {
			return fqDecision{Code: fqCodeUnmanaged, Horizon: horizon,
				Reason: "账户已有持仓但没有调仓记录，为避免误动非本策略持仓，不调仓（需人工清仓后才会首次调仓）"}
		}
		if fqUSWindowBlocked(cfg, now) {
			return fqDecision{Code: fqCodeWeekend, Horizon: horizon,
				Reason: fqUSRebalanceBlockReason(cfg)}
		}
		return fqDecision{Rebalance: true, Code: fqCodeRebalance, Horizon: horizon, Reason: "首次调仓（账户空仓）"}
	}
	last, err := time.Parse(factorDateFmt, lastAsOf)
	if err != nil {
		return fqDecision{Code: fqCodeInvalid, Horizon: horizon, Reason: fmt.Sprintf("已持久化的 last_as_of=%q 无法解析", lastAsOf)}
	}
	if cfg != nil && cfg.RebalanceOnRunID && t.RunID != "" {
		if lastRunID != "" && t.RunID == lastRunID {
			return fqDecision{Code: fqCodeTooSoon, Horizon: horizon,
				Reason: fmt.Sprintf("当前 run_id=%s 已完成调仓，等待下一周期更新", t.RunID)}
		}
		if fqUSWindowBlocked(cfg, now) {
			return fqDecision{Code: fqCodeWeekend, Horizon: horizon,
				Reason: fqUSRebalanceBlockReason(cfg)}
		}
		return fqDecision{Rebalance: true, Code: fqCodeRebalance, Horizon: horizon,
			Reason: fmt.Sprintf("检测到新周期 run_id=%s（上次 %s）", t.RunID, lastRunID)}
	}
	if gap := fqDaysBetween(last, t.asOfDate); gap < horizon {
		return fqDecision{Code: fqCodeTooSoon, Horizon: horizon,
			Reason: fmt.Sprintf("距上次调仓 as_of=%s 仅 %d 天，未满 horizon=%d 天", lastAsOf, gap, horizon)}
	}
	if fqUSWindowBlocked(cfg, now) {
		return fqDecision{Code: fqCodeWeekend, Horizon: horizon,
			Reason: fqUSRebalanceBlockReason(cfg)}
	}
	return fqDecision{Rebalance: true, Code: fqCodeRebalance, Horizon: horizon,
		Reason: fmt.Sprintf("距上次调仓 as_of=%s 已 %d 天 ≥ horizon=%d", lastAsOf, fqDaysBetween(last, t.asOfDate), horizon)}
}

var fqETLoc = func() *time.Location {
	loc, err := time.LoadLocation("America/New_York")
	if err != nil {
		panic(err)
	}
	return loc
}()

func fqUSRebalanceBlockReason(cfg *store.FactorQuantConfig) string {
	if cfg != nil && cfg.EffectiveUSRebalanceSchedule() == store.FactorQuantUSScheduleRTHOnly {
		return "美股非正盘流动性时段（仅美东交易日 09:45–15:45 执行，半日市 09:45–12:45），跳过调仓以避免盘前薄盘口与开盘跳空滑点，下一正盘窗口自动执行"
	}
	return "美股非 5×23 活跃窗口（美东周日 21:00–周五 20:00，避开每日 20:00–21:00 休市、NYSE 假日及开收盘前后 15 分钟缓冲），跳过调仓，下一活跃窗口自动执行"
}

func fqUSRTHRebalanceOpen(now time.Time) bool {
	open, close, ok := usstock.SessionBounds(now)
	if !ok {
		return false
	}
	start := open.Add(fqUSLiveOpenBuffer)
	end := close.Add(-fqUSLiveCloseBuffer)
	return !now.Before(start) && now.Before(end)
}

func fqUSRebalanceOpenFor(cfg *store.FactorQuantConfig, now time.Time) bool {
	if cfg != nil && cfg.EffectiveUSRebalanceSchedule() == store.FactorQuantUSScheduleRTHOnly {
		return fqUSRTHRebalanceOpen(now)
	}
	return fqUSLiveRebalanceOpen(now)
}

// fqUSWindowBlocked reports whether a US factor_quant rebalance, retry, rolling,
// or flatten operation must wait for the configured US session window. Live US
// always enforces the configured schedule (5×23 default or rth_only); paper US
// defaults to unconstrained unless rth_only is explicitly configured.
func fqUSWindowBlocked(cfg *store.FactorQuantConfig, now time.Time) bool {
	if !cfg.IsUS() {
		return false
	}
	rthOnly := cfg.EffectiveUSRebalanceSchedule() == store.FactorQuantUSScheduleRTHOnly
	if !cfg.AllowLive && !rthOnly {
		return false
	}
	return !fqUSRebalanceOpenFor(cfg, now)
}

// fqUSLiveRebalanceOpen reports whether `now` falls inside the US 5×23 active
// rebalance window (Sun 21:00–Fri 20:00 ET, excluding the 20:00–21:00 ET daily
// closed break, NYSE holidays, and 15-minute safety buffers around the 21:00 ET
// open, 09:30 ET regular open, regular close, and 20:00 ET break/close).
func fqUSLiveRebalanceOpen(now time.Time) bool {
	if usstock.SessionAt(now) == usstock.SessionClosed {
		return false
	}
	et := now.In(fqETLoc)
	dayBreakStart := time.Date(et.Year(), et.Month(), et.Day(), 20, 0, 0, 0, fqETLoc)
	dayBreakEnd := time.Date(et.Year(), et.Month(), et.Day(), 21, 0, 0, 0, fqETLoc)
	if !now.Before(dayBreakStart.Add(-fqUSLiveCloseBuffer)) && now.Before(dayBreakStart) {
		return false
	}
	if !now.Before(dayBreakEnd) && now.Before(dayBreakEnd.Add(fqUSLiveOpenBuffer)) {
		return false
	}
	if open, close, ok := usstock.SessionBounds(now); ok {
		if !now.Before(open) && now.Before(open.Add(fqUSLiveOpenBuffer)) {
			return false
		}
		if !now.Before(close.Add(-fqUSLiveCloseBuffer)) && now.Before(close) {
			return false
		}
	}
	return true
}

// ------------------------------------------------------------ order planner

const (
	fqSideLong  = "long"
	fqSideShort = "short"

	fqKindClose    = "close"    // flatten a symbol (absent from the weights, or the wrong side)
	fqKindReduce   = "reduce"   // shrink a same-side position
	fqKindIncrease = "increase" // grow a same-side position
	fqKindOpen     = "open"     // new position (including the re-open after a flip)
)

// fqPosition is one held position (Qty > 0 whatever the side).
type fqPosition struct {
	Symbol      string
	Side        string // fqSideLong | fqSideShort
	Qty         float64
	Entry       float64
	Mark        float64
	Unrealized  float64 // exchange-reported unrealized PnL (0 => derived from Entry/Mark/Qty)
	Leverage    float64 // effective leverage (0 => fallback to config leverage or 1)
	Stop        float64 // active stop-loss level persisted on US paper ledger (0 = none)
	InitialStop float64 // write-once opening stop-loss anchor (0 = unset)
}

// fqOrder is one planned market order.
type fqOrder struct {
	Symbol   string
	Kind     string // fqKind*
	Side     string // position side being traded: fqSideLong | fqSideShort
	Qty      float64
	CloseAll bool // full close: the executor passes quantity 0 ("everything")
	Price    float64
	Notional float64
	Target   float64 // signed target notional of the symbol (0 for closes)
	Reason   string
}

// Action maps to the decision-record vocabulary.
func (o fqOrder) Action() string {
	closing := o.Kind == fqKindClose || o.Kind == fqKindReduce
	switch {
	case closing && o.Side == fqSideLong:
		return "close_long"
	case closing:
		return "close_short"
	case o.Side == fqSideLong:
		return "open_long"
	default:
		return "open_short"
	}
}

// opens reports whether the order adds exposure (open / increase).
func (o fqOrder) opens() bool { return o.Kind == fqKindOpen || o.Kind == fqKindIncrease }

func (o fqOrder) phase() int {
	switch o.Kind {
	case fqKindClose:
		return 0
	case fqKindReduce:
		return 1
	}
	return 2
}

// fqSkip is a symbol the plan deliberately leaves alone.
type fqSkip struct {
	Symbol string
	Reason string
}

// fqPlanInput is everything the planner needs.
type fqPlanInput struct {
	Positions       []fqPosition
	Equity          float64
	Prices          map[string]float64
	Weights         map[string]float64
	CapitalFraction float64
	Band            float64 // fraction of the target notional
	MinOrder        float64 // USDT
	LongOnly        bool           // us: negative weights are ignored
	Flatten         bool           // stale flatten: close every held side with empty weights
	TPLocked        map[string]int // "SYMBOL:side" -> 1 (half TP taken) | 2 (full TP closed); blocks open/increase
	// Format rounds a quantity to the venue's lot size (nil = identity). It
	// returns 0 when the quantity is below the venue minimum; an error marks
	// the symbol unplannable.
	Format func(symbol string, qty, price float64) (float64, error)
}

// fqPlan is the ordered result.
type fqPlan struct {
	Budget float64 // equity × capital fraction
	Orders []fqOrder
	Skips  []fqSkip
}

func fqSign(v float64) int {
	switch {
	case v > 0:
		return 1
	case v < 0:
		return -1
	}
	return 0
}

func fqSideOf(sign int) string {
	if sign > 0 {
		return fqSideLong
	}
	return fqSideShort
}

// fqTwoSidedSymbols reports only live long/short pairs, in stable log order.
func fqTwoSidedSymbols(positions []fqPosition) []string {
	sides := map[string]uint8{}
	for _, p := range positions {
		if p.Qty > 0 {
			switch p.Side {
			case fqSideLong:
				sides[p.Symbol] |= 1
			case fqSideShort:
				sides[p.Symbol] |= 2
			}
		}
	}
	var symbols []string
	for symbol, mask := range sides {
		if mask == 3 {
			symbols = append(symbols, symbol)
		}
	}
	sort.Strings(symbols)
	return symbols
}

// fqPlanRetryOrders also reconciles both sides left by a failed flip: the
// original pass can fail to close the old side while opening the target side.
// Keep that target holding in the ordinary band calculation, and plan full
// closes for every unwanted side independently of the symbol-keyed planner.
func fqPlanRetryOrders(in fqPlanInput) fqPlan {
	var wanted, unwanted []fqPosition
	for _, p := range in.Positions {
		w := in.Weights[p.Symbol]
		if w == 0 || (in.LongOnly && w < 0) || p.Side != fqSideOf(fqSign(w)) {
			unwanted = append(unwanted, p)
		} else {
			wanted = append(wanted, p)
		}
	}
	in.Positions = wanted
	plan := fqPlanOrders(in)
	in.Positions, in.Weights, in.Flatten = unwanted, nil, true
	closes := fqPlanOrders(in)
	plan.Orders = append(closes.Orders, plan.Orders...)
	return plan
}

// fqPlanOrders turns current holdings + target weights into ordered orders:
// closes (absent symbols, opposite side) first, then reductions, then
// increases / opens, so margin is released before it is consumed.
func fqPlanOrders(in fqPlanInput) fqPlan {
	plan := fqPlan{}
	cf := in.CapitalFraction
	if cf <= 0 || cf > 1 {
		cf = 1
	}
	plan.Budget = in.Equity * cf
	// Empty targets close every position, including both sides of a hedged
	// symbol. Full closes bypass lot-size, minimum-order and rebalance bands.
	if in.Flatten && len(in.Weights) == 0 {
		for _, p := range in.Positions {
			if p.Qty <= 0 {
				continue
			}
			price := in.Prices[p.Symbol]
			if price <= 0 {
				price = p.Mark
			}
			plan.Orders = append(plan.Orders, fqOrder{Symbol: p.Symbol, Kind: fqKindClose, Side: p.Side, Qty: p.Qty,
				CloseAll: true, Price: price, Notional: p.Qty * price, Reason: "不在目标权重中，平仓"})
		}
		sort.SliceStable(plan.Orders, func(i, j int) bool {
			if plan.Orders[i].Symbol != plan.Orders[j].Symbol {
				return plan.Orders[i].Symbol < plan.Orders[j].Symbol
			}
			return plan.Orders[i].Side < plan.Orders[j].Side
		})
		return plan
	}
	// Reuse side reconciliation rather than hiding a leg in the symbol map.
	// Retry planning partitions by target side before calling us again; its
	// unwanted legs use the full-close branch above, so this cannot recurse.
	if len(fqTwoSidedSymbols(in.Positions)) > 0 {
		return fqPlanRetryOrders(in)
	}
	format := in.Format
	if format == nil {
		format = func(_ string, qty, _ float64) (float64, error) { return qty, nil }
	}

	held := map[string]fqPosition{}
	for _, p := range in.Positions {
		if p.Qty > 0 {
			held[p.Symbol] = p
		}
	}
	symbols := map[string]bool{}
	for s := range held {
		symbols[s] = true
	}
	for s, w := range in.Weights {
		if w != 0 {
			symbols[s] = true
		}
	}
	names := make([]string, 0, len(symbols))
	for s := range symbols {
		names = append(names, s)
	}
	sort.Strings(names)

	skip := func(sym, reason string) { plan.Skips = append(plan.Skips, fqSkip{Symbol: sym, Reason: reason}) }

	for _, sym := range names {
		pos, isHeld := held[sym]
		w := in.Weights[sym]
		if in.LongOnly && w < 0 {
			skip(sym, "只做多市场，忽略负权重")
			w = 0
		}
		price := in.Prices[sym]
		if price <= 0 && isHeld {
			price = pos.Mark
		}
		sign := fqSign(w)
		target := w * plan.Budget // signed target notional

		// Positions the targets no longer want (absent, or the other side).
		if isHeld && (sign == 0 || fqSideOf(sign) != pos.Side) {
			reason := "不在目标权重中，平仓"
			if sign != 0 {
				reason = "目标方向相反，先平仓"
			}
			plan.Orders = append(plan.Orders, fqOrder{Symbol: sym, Kind: fqKindClose, Side: pos.Side, Qty: pos.Qty, CloseAll: true,
				Price: price, Notional: pos.Qty * price, Reason: reason})
			isHeld = false
		}
		if sign == 0 {
			continue
		}
		if price <= 0 {
			skip(sym, "缺少可用价格，无法下单")
			continue
		}
		side := fqSideOf(sign)
		absTarget := math.Abs(target)

		if !isHeld { // new exposure (or the re-open after a flip)
			if stage := in.TPLocked[sym+":"+side]; stage >= 1 {
				skip(sym, fqTPLockSkipReason(stage, true))
				continue
			}
			if absTarget < in.MinOrder {
				skip(sym, fmt.Sprintf("目标名义 %.2f 低于最小下单额 %.2f", absTarget, in.MinOrder))
				continue
			}
			qty, err := format(sym, absTarget/price, price)
			if err != nil {
				skip(sym, "数量取整失败："+err.Error())
				continue
			}
			if qty <= 0 || qty*price < in.MinOrder {
				skip(sym, fmt.Sprintf("取整后数量 %.8g（名义 %.2f）低于下单下限", qty, qty*price))
				continue
			}
			plan.Orders = append(plan.Orders, fqOrder{Symbol: sym, Kind: fqKindOpen, Side: side, Qty: qty, Price: price,
				Notional: qty * price, Target: target, Reason: "按目标权重建仓"})
			continue
		}

		// Same side: move the held notional towards the target.
		cur := pos.Qty * price
		diff := absTarget - cur
		if math.Abs(diff) < in.Band*absTarget {
			skip(sym, fmt.Sprintf("目标 %.2f 与现有 %.2f 之差 %.2f 在 %.0f%% 调仓带内", absTarget, cur, math.Abs(diff), in.Band*100))
			continue
		}
		qty, err := format(sym, math.Abs(diff)/price, price)
		if err != nil {
			skip(sym, "数量取整失败："+err.Error())
			continue
		}
		if qty <= 0 || qty*price < in.MinOrder {
			skip(sym, fmt.Sprintf("调整量取整后 %.8g（名义 %.2f）低于下单下限", qty, qty*price))
			continue
		}
		if diff < 0 {
			if qty >= pos.Qty {
				plan.Orders = append(plan.Orders, fqOrder{Symbol: sym, Kind: fqKindClose, Side: side, Qty: pos.Qty, CloseAll: true,
					Price: price, Notional: pos.Qty * price, Target: target, Reason: "减仓量不小于持仓，全平"})
				continue
			}
			plan.Orders = append(plan.Orders, fqOrder{Symbol: sym, Kind: fqKindReduce, Side: side, Qty: qty, Price: price,
				Notional: qty * price, Target: target, Reason: "高于目标，减仓"})
			continue
		}
		if stage := in.TPLocked[sym+":"+side]; stage >= 1 {
			skip(sym, fqTPLockSkipReason(stage, false))
			continue
		}
		plan.Orders = append(plan.Orders, fqOrder{Symbol: sym, Kind: fqKindIncrease, Side: side, Qty: qty, Price: price,
			Notional: qty * price, Target: target, Reason: "低于目标，加仓"})
	}

	// Stable by phase; symbols are already alphabetical within a phase.
	sort.SliceStable(plan.Orders, func(i, j int) bool { return plan.Orders[i].phase() < plan.Orders[j].phase() })
	return plan
}

// fqSummaryLine renders one order for logs and records.
func (o fqOrder) summary() string {
	return fmt.Sprintf("%s %s %s qty=%.8g @%.6g 名义=%.2f", o.Action(), o.Symbol, strings.ToUpper(o.Side), o.Qty, o.Price, o.Notional)
}

// fqRedistributeUntradableWeights drops new-entry symbols whose target notional
// or quantized lot falls below minOrder/exchange minimums on small accounts and
// redistributes their weight across tradable same-side symbols up to maxNameWeight.
// If one leg still cannot absorb its target gross after redistribution, the
// opposite leg is scaled proportionally to preserve the intended long/short ratio.
func fqRedistributeUntradableWeights(
	positions []fqPosition,
	budget float64,
	prices map[string]float64,
	weights map[string]float64,
	minOrder float64,
	longOnly bool,
	maxNameWeight float64,
	format func(symbol string, qty, price float64) (float64, error),
) (map[string]float64, []fqSkip, []string) {
	if budget <= 0 || len(weights) == 0 {
		return weights, nil, nil
	}
	baseCap := maxNameWeight
	if baseCap <= 0 {
		baseCap = fqRegimeMaxNameWeight
	}
	heldMap := make(map[string]fqPosition, len(positions))
	for _, p := range positions {
		if p.Qty > 0 {
			heldMap[p.Symbol] = p
		}
	}

	origLong := map[string]float64{}
	origShort := map[string]float64{}
	untouched := map[string]float64{}
	heldSameSide := map[string]bool{}
	priceMap := map[string]float64{}
	var longNames, shortNames []string
	origLongGross, origShortGross := 0.0, 0.0

	names := make([]string, 0, len(weights))
	for sym := range weights {
		names = append(names, sym)
	}
	sort.Strings(names)
	for _, sym := range names {
		w := weights[sym]
		if w == 0 {
			continue
		}
		if longOnly && w < 0 {
			untouched[sym] = w
			continue
		}
		side := fqSideOf(fqSign(w))
		pos, isHeld := heldMap[sym]
		sameSide := isHeld && pos.Side == side
		price := prices[sym]
		if price <= 0 && isHeld {
			price = pos.Mark
		}
		if price <= 0 {
			untouched[sym] = w
			continue
		}
		heldSameSide[sym] = sameSide
		priceMap[sym] = price
		if w > 0 {
			origLong[sym] = w
			origLongGross += w
			longNames = append(longNames, sym)
		} else {
			origShort[sym] = -w
			origShortGross += -w
			shortNames = append(shortNames, sym)
		}
	}

	waterFillSide := func(active []string, origAbs, symCap map[string]float64, targetGross float64) (map[string]float64, float64) {
		alloc := make(map[string]float64, len(active))
		if len(active) == 0 || targetGross <= 0 {
			return alloc, 0
		}
		unlocked := make([]string, len(active))
		copy(unlocked, active)
		rem := targetGross
		for len(unlocked) > 0 && rem > 1e-12 {
			sumOrig := 0.0
			for _, s := range unlocked {
				sumOrig += origAbs[s]
			}
			if sumOrig <= 0 {
				break
			}
			iterRem := rem
			var nextUnlocked []string
			cappedAny := false
			for _, s := range unlocked {
				share := iterRem * (origAbs[s] / sumOrig)
				if cap := symCap[s]; share >= cap-1e-12 {
					alloc[s] = cap
					rem -= cap
					cappedAny = true
				} else {
					alloc[s] = share
					nextUnlocked = append(nextUnlocked, s)
				}
			}
			if rem < 0 {
				rem = 0
			}
			if !cappedAny {
				break
			}
			unlocked = nextUnlocked
		}
		achieved := 0.0
		for _, v := range alloc {
			achieved += v
		}
		return alloc, achieved
	}

	isTradable := func(sym string, wAbs float64) bool {
		if heldSameSide[sym] {
			return true
		}
		notional := wAbs * budget
		if notional < minOrder {
			return false
		}
		if format != nil {
			qty, err := format(sym, notional/priceMap[sym], priceMap[sym])
			if err != nil {
				// Preserve format-error symbols so fqPlanOrders surfaces the original error skip.
				return true
			}
			if qty <= 0 || qty*priceMap[sym] < minOrder {
				return false
			}
		}
		return true
	}

	resolveSide := func(sideNames []string, origAbs map[string]float64, targetGross float64) (map[string]float64, float64, []fqSkip) {
		if len(sideNames) == 0 || targetGross <= 0 {
			return map[string]float64{}, 0, nil
		}
		symCap := make(map[string]float64, len(sideNames))
		for _, s := range sideNames {
			symCap[s] = math.Max(baseCap, origAbs[s])
		}
		active := make([]string, len(sideNames))
		copy(active, sideNames)
		var skips []fqSkip

		for len(active) > 0 {
			alloc, achieved := waterFillSide(active, origAbs, symCap, targetGross)
			var impossible []string
			for _, s := range active {
				if !heldSameSide[s] && !isTradable(s, symCap[s]) {
					impossible = append(impossible, s)
				}
			}
			if len(impossible) > 0 {
				dropSet := make(map[string]bool, len(impossible))
				for _, s := range impossible {
					dropSet[s] = true
					skips = append(skips, fqSkip{Symbol: s, Reason: "低于下单下限（名义/步长不足），已按同侧重分配权重"})
				}
				var next []string
				for _, s := range active {
					if !dropSet[s] {
						next = append(next, s)
					}
				}
				active = next
				continue
			}

			var worst string
			worstAlloc := math.Inf(1)
			for _, s := range active {
				if !heldSameSide[s] && !isTradable(s, alloc[s]) {
					if alloc[s] < worstAlloc-1e-12 || (math.Abs(alloc[s]-worstAlloc) <= 1e-12 && (worst == "" || s < worst)) {
						worst = s
						worstAlloc = alloc[s]
					}
				}
			}
			if worst == "" {
				return alloc, achieved, skips
			}
			skips = append(skips, fqSkip{Symbol: worst, Reason: "低于下单下限（名义/步长不足），已按同侧重分配权重"})
			var next []string
			for _, s := range active {
				if s != worst {
					next = append(next, s)
				}
			}
			active = next
		}
		return map[string]float64{}, 0, skips
	}

	targetLongGross := origLongGross
	targetShortGross := origShortGross
	var longAlloc, shortAlloc map[string]float64
	var achievedLong, achievedShort float64
	var longSkips, shortSkips []fqSkip
	var warnings []string

	for iter := 0; iter < 4; iter++ {
		longAlloc, achievedLong, longSkips = resolveSide(longNames, origLong, targetLongGross)
		shortAlloc, achievedShort, shortSkips = resolveSide(shortNames, origShort, targetShortGross)

		if len(longSkips) == 0 && len(shortSkips) == 0 && iter == 0 {
			return weights, nil, nil
		}
		if origLongGross <= 0 || origShortGross <= 0 || longOnly {
			break
		}
		lRatio := achievedLong / origLongGross
		sRatio := achievedShort / origShortGross
		if lRatio < sRatio-1e-6 {
			newShortTarget := origShortGross * (lRatio / sRatio)
			if math.Abs(newShortTarget-targetShortGross) <= 1e-6 {
				break
			}
			targetShortGross = newShortTarget
			continue
		}
		if sRatio < lRatio-1e-6 {
			newLongTarget := origLongGross * (sRatio / lRatio)
			if math.Abs(newLongTarget-targetLongGross) <= 1e-6 {
				break
			}
			targetLongGross = newLongTarget
			continue
		}
		break
	}

	if len(longSkips) > 0 || len(shortSkips) > 0 {
		if origLongGross > 0 && origShortGross > 0 && !longOnly {
			if achievedLong < origLongGross-1e-4 || achievedShort < origShortGross-1e-4 {
				warnings = append(warnings, fmt.Sprintf("小资金下限重分配与对称降仓：多头目标 %.1f%%→%.1f%%（跳过 %d 只），空头目标 %.1f%%→%.1f%%（跳过 %d 只）",
					origLongGross*100, achievedLong*100, len(longSkips), origShortGross*100, achievedShort*100, len(shortSkips)))
			} else {
				warnings = append(warnings, fmt.Sprintf("小资金下限同侧重分配：跳过多头 %d 只、空头 %d 只，权重已按同侧重分配（多 %.1f%% / 空 %.1f%%）",
					len(longSkips), len(shortSkips), achievedLong*100, achievedShort*100))
			}
		} else {
			warnings = append(warnings, fmt.Sprintf("小资金下限同侧重分配：跳过 %d 只不可下单标的", len(longSkips)+len(shortSkips)))
		}
	}

	out := make(map[string]float64, len(longAlloc)+len(shortAlloc)+len(untouched))
	for s, w := range untouched {
		out[s] = w
	}
	for s, w := range longAlloc {
		out[s] = w
	}
	for s, w := range shortAlloc {
		out[s] = -w
	}
	allSkips := append(longSkips, shortSkips...)
	sort.Slice(allSkips, func(i, j int) bool { return allSkips[i].Symbol < allSkips[j].Symbol })
	return out, allSkips, warnings
}
