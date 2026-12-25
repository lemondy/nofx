package store

import (
	"errors"
	"fmt"
	"math"
	"strings"
	"time"
	"unicode/utf8"

	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

// StrategyTypeFactorQuant selects the programmatic factor strategy: no LLM, no
// AI decision cycle. A nightly job writes target weights to quant_targets.json
// and the trader rebalances a PAPER account towards them every `horizon` days
// (design: docs/architecture/FACTOR_QUANT_TRADER_DESIGN_2026-11-01.md).
const StrategyTypeFactorQuant = "factor_quant"

// Factor-quant markets.
const (
	FactorQuantMarketCrypto     = "crypto"
	FactorQuantMarketUS         = "us"
	FactorQuantMarketHK         = "hk"
	FactorQuantMarketCrossAsset = "cross_asset"
)

// FactorQuantConfig is the factor_quant strategy configuration. Zero values
// mean "use the documented default" (see the Effective* resolvers), except
// pointer-valued percentages where an explicit 0 disables protection.
type FactorQuantConfig struct {
	// Market: "crypto" (paper/live futures account, long/short), "us" (bStock
	// paper ledger, with optional paper perpetual shorts, or live equity perps),
	// or "hk" (paper/live Binance HK_EQUITY USDT-M perpetuals). Required.
	Market string `json:"market"`
	// Horizon in days; must equal the targets file's horizon. crypto default 3;
	// us and hk default 0 = accept the horizon given by the file.
	Horizon int `json:"horizon,omitempty"`
	// CapitalFraction of equity the weights are applied to, (0,1]; default 1.
	CapitalFraction float64 `json:"capital_fraction,omitempty"`
	// Leverage: futures leverage (crypto/hk paper & live, or us live) that
	// keeps margin sufficient; 1..10, default 3.
	Leverage int `json:"leverage,omitempty"`
	// RebalanceBandPct: a symbol whose target notional differs from the held
	// notional by less than this fraction of the target is left alone; [0,1),
	// default 0.10.
	RebalanceBandPct float64 `json:"rebalance_band_pct,omitempty"`
	// MinOrderUSDT: smallest order notional; default 10.
	MinOrderUSDT float64 `json:"min_order_usdt,omitempty"`
	// LongStopPct: crypto only, stop on longs at entry*(1-LongStopPct).
	// nil = default 0.2; explicit 0 disables. Valid [0,1).
	LongStopPct *float64 `json:"long_stop_pct,omitempty"`
	// ShortStopPct: crypto only, stop on shorts at entry*(1+ShortStopPct).
	// nil = default 0.2; explicit 0 disables. Valid [0,10].
	ShortStopPct *float64 `json:"short_stop_pct,omitempty"`
	// TakeProfitHalfROEPct: single-position entry-margin ROE threshold at which 50%
	// of the position is closed once per rebalance cycle. nil = default 0
	// (disabled; explicit positive value required to enable). Valid >= 0.
	TakeProfitHalfROEPct *float64 `json:"take_profit_half_roe_pct,omitempty"`
	// TakeProfitFullROEPct: single-position entry-margin ROE threshold at which 100%
	// of the position is closed for the rest of the rebalance cycle. nil =
	// default 0 (disabled; explicit positive value required to enable). Valid >= 0.
	TakeProfitFullROEPct *float64 `json:"take_profit_full_roe_pct,omitempty"`
	// Portfolio breakers apply to both markets. nil = defaults; 0 disables.
	MaxDrawdownPct  *float64 `json:"max_drawdown_pct,omitempty"`
	DrawdownWarnPct *float64 `json:"drawdown_warn_pct,omitempty"`
	DailyLossPct    *float64 `json:"daily_loss_pct,omitempty"`
	// A new nonempty ID manually resets the drawdown latch and equity peak.
	KillResetID string `json:"kill_reset_id,omitempty"`
	// MaxStaleDays: targets whose as_of is older than this many days (UTC)
	// are not traded; default horizon+2.
	MaxStaleDays int `json:"max_stale_days,omitempty"`
	// FlattenAfterDays: flatten owned positions when no rebalance is possible
	// and last_as_of is older than this; 0 = horizon+max_stale_days, -1 = off.
	FlattenAfterDays int `json:"flatten_after_days,omitempty"`
	// RegimeTilt enables pre-rebalance bull/bear market trend detection:
	// bull => up to 20 longs / max 10 shorts (~2:1 gross), bear => up to 20 shorts /
	// max 10 longs (~2:1 gross), chop => symmetric. nil = default true.
	RegimeTilt *bool `json:"regime_tilt,omitempty"`
	// RollingExit enables intra-horizon alpha-decay early exit and 1/H rolling
	// rebalance on intermediate days when a newer quant_targets.json includes
	// cross-sectional rank percentiles (pct). nil = default true.
	RollingExit *bool `json:"rolling_exit,omitempty"`
	// VolAdaptiveStop enables volatility-adaptive initial stop distance
	// (2.5*sigma30*sqrt(H)) and high-profit Chandelier trailing stop lock-in
	// (plus paper stop checks for US stock positions). nil = default true.
	VolAdaptiveStop *bool `json:"vol_adaptive_stop,omitempty"`
	// DrawdownScale enables tiered portfolio drawdown position scaling
	// (10%->0.70x, 15%->0.40x, 20%->0.25x) before the hard drawdown breaker.
	// nil = default true.
	DrawdownScale *bool `json:"drawdown_scale,omitempty"`
	// USFeeBps / USSlippageBps: US only, trading costs of the bStock paper
	// ledger, in basis points per fill. Buys fill at quote*(1+slippage), sells
	// at quote*(1-slippage); the fee is a fraction of the notional deducted from
	// paper cash. nil = defaults (fee 10 = Binance spot 0.1%, slippage 3);
	// explicit 0 disables. Valid 0..100.
	USFeeBps      *float64 `json:"us_fee_bps,omitempty"`
	USSlippageBps *float64 `json:"us_slippage_bps,omitempty"`
	// USShortMode: US only; "" / "off" disables shorts, "paper" enables
	// perpetual shorts in the paper ledger. Live shorts are never allowed.
	USShortMode string `json:"us_short_mode,omitempty"`
	// USShortFeeBps: US only; nil = 4 bp, explicit 0 disables. Valid 0..100.
	USShortFeeBps *float64 `json:"us_short_fee_bps,omitempty"`
	// USRebalanceSchedule: US only; "" / "5x23" (default) runs across the
	// US 5×23 active window (Sun 21:00–Fri 20:00 ET, excl. 20:00–21:00 break,
	// holidays & buffers); "rth_only" restricts to 09:45–15:45 ET.
	USRebalanceSchedule string `json:"us_rebalance_schedule,omitempty"`
	// TargetsPath overrides $FACTOR_MINING_DIR/{market}/quant_targets.json.
	TargetsPath string `json:"targets_path,omitempty"`
	// RebalanceOnRunID allows rebalancing whenever a newer non-empty run_id arrives
	// within max_stale_days (enables intraday, e.g. 4h, target refresh). Default false
	// preserves exact daily horizon-gated behavior.
	RebalanceOnRunID bool `json:"rebalance_on_run_id,omitempty"`
	// SizeTier restricts factor_quant targets by liquidity/size tier:
	// "" / "all" (default), "mega_large", or "mid_small".
	SizeTier string `json:"size_tier,omitempty"`
	// MaxMidSmallExposurePct caps total |weight| of mid_small symbols as a
	// percentage of equity (0 = disabled; valid (0, 100]).
	MaxMidSmallExposurePct float64 `json:"max_mid_small_exposure_pct,omitempty"`
	// MaxPositionsPerSide concentrates each leg (long/short) to at most N top
	// factor-ranked symbols, rescaling kept weights to preserve leg gross budget.
	// 0 = disabled (use full quantile/regime leg size). Valid 0..50.
	MaxPositionsPerSide int `json:"max_positions_per_side,omitempty"`
	// MaxShortGrossPct caps total |short weight| as a percentage of equity
	// (0 = disabled; valid (0, 100]), preventing bear regime_tilt from exceeding it.
	MaxShortGrossPct float64 `json:"max_short_gross_pct,omitempty"`
	// AllowLive: explicit opt-in to run on a live Binance Futures
	// account instead of paper. Default false (paper-only).
	AllowLive bool `json:"allow_live,omitempty"`
}

const (
	FactorQuantSizeTierAll       = "all"
	FactorQuantSizeTierMegaLarge = "mega_large"
	FactorQuantSizeTierMidSmall  = "mid_small"

	FactorQuantUSSchedule5x23    = "5x23"
	FactorQuantUSScheduleRTHOnly = "rth_only"
)

const (
	defaultFactorQuantCryptoHorizon = 3
	defaultFactorQuantLeverage      = 3
	defaultFactorQuantBand          = 0.10
	defaultFactorQuantMinOrder      = 10.0
	defaultFactorQuantLongStop      = 0.2
	defaultFactorQuantShortStop     = 0.2
	defaultFactorQuantTPHalfROE     = 0.0
	defaultFactorQuantTPFullROE     = 0.0
	defaultFactorQuantMaxDrawdown   = 0.25
	defaultFactorQuantDrawdownWarn  = 0.15
	defaultFactorQuantDailyLoss     = 0.07
	defaultFactorQuantUSFeeBps      = 10.0
	defaultFactorQuantUSShortFeeBps = 4.0
	defaultFactorQuantUSSlippageBps = 3.0
	maxFactorQuantUSCostBps         = 100.0
)

func (f *FactorQuantConfig) IsCrypto() bool     { return f != nil && f.Market == FactorQuantMarketCrypto }
func (f *FactorQuantConfig) IsUS() bool         { return f != nil && f.Market == FactorQuantMarketUS }
func (f *FactorQuantConfig) IsHK() bool         { return f != nil && f.Market == FactorQuantMarketHK }
func (f *FactorQuantConfig) IsCrossAsset() bool { return f != nil && f.Market == FactorQuantMarketCrossAsset }

// EffectiveHorizon: configured horizon, crypto 3 when unset, us/hk 0 (= follow the file).
func (f *FactorQuantConfig) EffectiveHorizon() int {
	if f == nil {
		return 0
	}
	if f.Horizon > 0 {
		return f.Horizon
	}
	if f.IsCrypto() {
		return defaultFactorQuantCryptoHorizon
	}
	return 0
}

// EffectiveCapitalFraction: (0,1], default 1.
func (f *FactorQuantConfig) EffectiveCapitalFraction() float64 {
	if f == nil || f.CapitalFraction <= 0 {
		return 1
	}
	return f.CapitalFraction
}

// EffectiveLeverage: 1..10, default 3.
func (f *FactorQuantConfig) EffectiveLeverage() int {
	if f == nil || f.Leverage <= 0 {
		return defaultFactorQuantLeverage
	}
	return f.Leverage
}

// EffectiveBand: rebalance band as a fraction of the target notional.
func (f *FactorQuantConfig) EffectiveBand() float64 {
	if f == nil || f.RebalanceBandPct <= 0 {
		return defaultFactorQuantBand
	}
	return f.RebalanceBandPct
}

// EffectiveMinOrderUSDT: minimum order notional.
func (f *FactorQuantConfig) EffectiveMinOrderUSDT() float64 {
	if f == nil || f.MinOrderUSDT <= 0 {
		return defaultFactorQuantMinOrder
	}
	return f.MinOrderUSDT
}

// EffectiveLongStopPct: nil = default 0.2; 0 = no stop.
func (f *FactorQuantConfig) EffectiveLongStopPct() float64 {
	if f == nil || f.LongStopPct == nil {
		return defaultFactorQuantLongStop
	}
	return *f.LongStopPct
}

// EffectiveShortStopPct: nil = default 0.2; 0 = no stop.
func (f *FactorQuantConfig) EffectiveShortStopPct() float64 {
	if f == nil || f.ShortStopPct == nil {
		return defaultFactorQuantShortStop
	}
	return *f.ShortStopPct
}

func (f *FactorQuantConfig) EffectiveMaxDrawdownPct() float64 {
	if f == nil || f.MaxDrawdownPct == nil {
		return defaultFactorQuantMaxDrawdown
	}
	return *f.MaxDrawdownPct
}

func (f *FactorQuantConfig) EffectiveDrawdownWarnPct() float64 {
	if f == nil || f.DrawdownWarnPct == nil {
		return defaultFactorQuantDrawdownWarn
	}
	return *f.DrawdownWarnPct
}

func (f *FactorQuantConfig) EffectiveDailyLossPct() float64 {
	if f == nil || f.DailyLossPct == nil {
		return defaultFactorQuantDailyLoss
	}
	return *f.DailyLossPct
}

// EffectiveUSFeeBps: per-fill fee of the US paper ledger, basis points.
func (f *FactorQuantConfig) EffectiveUSFeeBps() float64 {
	if f == nil || f.USFeeBps == nil {
		return defaultFactorQuantUSFeeBps
	}
	return *f.USFeeBps
}

func (f *FactorQuantConfig) EffectiveUSShortMode() string {
	if f == nil || f.USShortMode == "" {
		return "off"
	}
	return f.USShortMode
}

func (f *FactorQuantConfig) EffectiveUSShortFeeBps() float64 {
	if f == nil || f.USShortFeeBps == nil {
		return defaultFactorQuantUSShortFeeBps
	}
	return *f.USShortFeeBps
}

// EffectiveUSRebalanceSchedule resolves the US rebalance schedule: "" / "5x23"
// (default) vs "rth_only".
func (f *FactorQuantConfig) EffectiveUSRebalanceSchedule() string {
	if f != nil && strings.ToLower(strings.TrimSpace(f.USRebalanceSchedule)) == FactorQuantUSScheduleRTHOnly {
		return FactorQuantUSScheduleRTHOnly
	}
	return FactorQuantUSSchedule5x23
}

// EffectiveUSSlippageBps: per-fill adverse slippage of the US paper ledger, basis points.
func (f *FactorQuantConfig) EffectiveUSSlippageBps() float64 {
	if f == nil || f.USSlippageBps == nil {
		return defaultFactorQuantUSSlippageBps
	}
	return *f.USSlippageBps
}

// EffectiveMaxStaleDays: configured value, else horizon+2. fileHorizon is the
// horizon given by the targets file, used when the config follows the file.
func (f *FactorQuantConfig) EffectiveMaxStaleDays(fileHorizon int) int {
	if f != nil && f.MaxStaleDays > 0 {
		return f.MaxStaleDays
	}
	h := f.EffectiveHorizon()
	if h <= 0 {
		h = fileHorizon
	}
	return h + 2
}

// EffectiveFlattenAfterDays: -1 disables flattening; 0 uses horizon plus the
// stale allowance. Without a configured/file horizon, the age anchor uses 3.
func (f *FactorQuantConfig) EffectiveFlattenAfterDays(fileHorizon int) int {
	if f != nil && f.FlattenAfterDays != 0 {
		return f.FlattenAfterDays
	}
	h := f.EffectiveHorizon()
	if h <= 0 {
		h = fileHorizon
	}
	if h <= 0 {
		h = defaultFactorQuantCryptoHorizon
	}
	return h + f.EffectiveMaxStaleDays(fileHorizon)
}

// EffectiveRegimeTilt reports whether bull/bear market trend asymmetric sizing
// (favored leg up to 20, counter leg max 10, ~2:1 gross tilt) is active.
// nil/omitted defaults to true.
func (f *FactorQuantConfig) EffectiveRegimeTilt() bool {
	if f == nil || f.RegimeTilt == nil {
		return true
	}
	return *f.RegimeTilt
}

// EffectiveRollingExit reports whether intra-horizon alpha-decay early exit and
// 1/H rolling replacement is active. nil/omitted defaults to true.
func (f *FactorQuantConfig) EffectiveRollingExit() bool {
	if f == nil || f.RollingExit == nil {
		return true
	}
	return *f.RollingExit
}

// EffectiveVolAdaptiveStop reports whether volatility-adaptive initial stops and
// high-profit Chandelier trailing stops are active. nil/omitted defaults to true.
func (f *FactorQuantConfig) EffectiveVolAdaptiveStop() bool {
	if f == nil || f.VolAdaptiveStop == nil {
		return true
	}
	return *f.VolAdaptiveStop
}

// EffectiveDrawdownScale reports whether tiered drawdown de-risking scales down
// CapitalFraction as drawdown approaches the breaker. nil/omitted defaults to true.
func (f *FactorQuantConfig) EffectiveDrawdownScale() bool {
	if f == nil || f.DrawdownScale == nil {
		return true
	}
	return *f.DrawdownScale
}

// EffectiveTakeProfitHalfROEPct: single-position entry-margin ROE threshold for
// 50% partial take-profit; nil defaults to 0 (disabled).
func (f *FactorQuantConfig) EffectiveTakeProfitHalfROEPct() float64 {
	if f == nil || f.TakeProfitHalfROEPct == nil {
		return defaultFactorQuantTPHalfROE
	}
	return *f.TakeProfitHalfROEPct
}

// EffectiveTakeProfitFullROEPct: single-position entry-margin ROE threshold for
// 100% full take-profit exit; nil defaults to 0 (disabled).
func (f *FactorQuantConfig) EffectiveTakeProfitFullROEPct() float64 {
	if f == nil || f.TakeProfitFullROEPct == nil {
		return defaultFactorQuantTPFullROE
	}
	return *f.TakeProfitFullROEPct
}

// EffectiveSizeTier resolves the liquidity/size-tier filter: nil and "" mean
// "all", otherwise returns normalized lowercase.
func (f *FactorQuantConfig) EffectiveSizeTier() string {
	if f == nil {
		return FactorQuantSizeTierAll
	}
	v := strings.ToLower(strings.TrimSpace(f.SizeTier))
	if v == "" {
		return FactorQuantSizeTierAll
	}
	return v
}

// Validate rejects unusable input; zero retains the documented defaults.
func (f *FactorQuantConfig) Validate() error {
	if f == nil {
		return fmt.Errorf("factor_quant configuration is required")
	}
	if f.Market != FactorQuantMarketCrypto && f.Market != FactorQuantMarketUS && f.Market != FactorQuantMarketHK && f.Market != FactorQuantMarketCrossAsset {
		return fmt.Errorf("factor_quant market must be %q, %q, %q, or %q", FactorQuantMarketCrypto, FactorQuantMarketUS, FactorQuantMarketHK, FactorQuantMarketCrossAsset)
	}
	if f.IsCrossAsset() && f.AllowLive {
		return fmt.Errorf("factor_quant market=%q is strictly paper-only: allow_live is not allowed", FactorQuantMarketCrossAsset)
	}
	if f.Horizon < 0 {
		return fmt.Errorf("factor_quant horizon must be >= 0")
	}
	if fqBadFloat(f.CapitalFraction) || f.CapitalFraction < 0 || f.CapitalFraction > 1 {
		return fmt.Errorf("factor_quant capital_fraction must be in (0,1]")
	}
	if f.Leverage < 0 || f.Leverage > 10 {
		return fmt.Errorf("factor_quant leverage must be 1..10")
	}
	if fqBadFloat(f.RebalanceBandPct) || f.RebalanceBandPct < 0 || f.RebalanceBandPct >= 1 {
		return fmt.Errorf("factor_quant rebalance_band_pct must be in [0,1)")
	}
	if fqBadFloat(f.MinOrderUSDT) || f.MinOrderUSDT < 0 {
		return fmt.Errorf("factor_quant min_order_usdt must be >= 0")
	}
	if f.LongStopPct != nil && (fqBadFloat(*f.LongStopPct) || *f.LongStopPct < 0 || *f.LongStopPct >= 1) {
		return fmt.Errorf("factor_quant long_stop_pct must be in [0,1)")
	}
	if f.ShortStopPct != nil && (fqBadFloat(*f.ShortStopPct) || *f.ShortStopPct < 0 || *f.ShortStopPct > 10) {
		return fmt.Errorf("factor_quant short_stop_pct must be in [0,10]")
	}
	if f.TakeProfitHalfROEPct != nil && (fqBadFloat(*f.TakeProfitHalfROEPct) || *f.TakeProfitHalfROEPct < 0) {
		return fmt.Errorf("factor_quant take_profit_half_roe_pct must be >= 0")
	}
	if f.TakeProfitFullROEPct != nil && (fqBadFloat(*f.TakeProfitFullROEPct) || *f.TakeProfitFullROEPct < 0) {
		return fmt.Errorf("factor_quant take_profit_full_roe_pct must be >= 0")
	}
	if half, full := f.EffectiveTakeProfitHalfROEPct(), f.EffectiveTakeProfitFullROEPct(); half > 0 && full > 0 && full <= half {
		return fmt.Errorf("factor_quant take_profit_full_roe_pct (%.2f) must be > take_profit_half_roe_pct (%.2f)", full, half)
	}
	for name, v := range map[string]*float64{"max_drawdown_pct": f.MaxDrawdownPct, "drawdown_warn_pct": f.DrawdownWarnPct, "daily_loss_pct": f.DailyLossPct} {
		if v != nil && (fqBadFloat(*v) || *v < 0 || *v >= 1) {
			return fmt.Errorf("factor_quant %s must be in [0,1)", name)
		}
	}
	if warn, maxDD := f.EffectiveDrawdownWarnPct(), f.EffectiveMaxDrawdownPct(); warn > 0 && maxDD > 0 && warn >= maxDD {
		return fmt.Errorf("factor_quant drawdown_warn_pct must be < effective max_drawdown_pct")
	}
	if utf8.RuneCountInString(f.KillResetID) > 64 || strings.ContainsRune(f.KillResetID, 0) {
		return fmt.Errorf("factor_quant kill_reset_id must be at most 64 characters and contain no NUL")
	}
	if !f.IsUS() && (f.USShortMode != "" || f.USShortFeeBps != nil || f.USRebalanceSchedule != "") {
		return fmt.Errorf("factor_quant us_short_mode, us_short_fee_bps and us_rebalance_schedule are only valid for market=us")
	}
	switch strings.ToLower(strings.TrimSpace(f.USRebalanceSchedule)) {
	case "", FactorQuantUSSchedule5x23, FactorQuantUSScheduleRTHOnly:
	default:
		return fmt.Errorf("factor_quant us_rebalance_schedule must be %q or %q, got %q", FactorQuantUSSchedule5x23, FactorQuantUSScheduleRTHOnly, f.USRebalanceSchedule)
	}
	switch f.EffectiveUSShortMode() {
	case "off", "paper":
	case "live":
		return fmt.Errorf("factor_quant us_short_mode=live is not supported: only paper shorts are allowed（仅模拟盘做空）")
	default:
		return fmt.Errorf("factor_quant us_short_mode must be off or paper, got %q", f.USShortMode)
	}
	for name, v := range map[string]*float64{"us_fee_bps": f.USFeeBps, "us_slippage_bps": f.USSlippageBps, "us_short_fee_bps": f.USShortFeeBps} {
		if v != nil && (fqBadFloat(*v) || *v < 0 || *v > maxFactorQuantUSCostBps) {
			return fmt.Errorf("factor_quant %s must be in [0,%g]", name, maxFactorQuantUSCostBps)
		}
	}
	if f.MaxStaleDays < 0 {
		return fmt.Errorf("factor_quant max_stale_days must be >= 0")
	}
	if f.FlattenAfterDays < -1 || f.FlattenAfterDays > 60 {
		return fmt.Errorf("factor_quant flatten_after_days must be -1 or 0..60")
	}
	if strings.ContainsRune(f.TargetsPath, 0) {
		return fmt.Errorf("factor_quant targets_path is invalid")
	}
	switch f.EffectiveSizeTier() {
	case FactorQuantSizeTierAll, FactorQuantSizeTierMegaLarge, FactorQuantSizeTierMidSmall:
	default:
		return fmt.Errorf("factor_quant size_tier must be %q, %q, or %q, got %q", FactorQuantSizeTierAll, FactorQuantSizeTierMegaLarge, FactorQuantSizeTierMidSmall, f.SizeTier)
	}
	if fqBadFloat(f.MaxMidSmallExposurePct) || f.MaxMidSmallExposurePct < 0 || f.MaxMidSmallExposurePct > 100 {
		return fmt.Errorf("factor_quant max_mid_small_exposure_pct must be 0 or in (0,100]")
	}
	if f.MaxPositionsPerSide < 0 || f.MaxPositionsPerSide > 50 {
		return fmt.Errorf("factor_quant max_positions_per_side must be in [0,50]")
	}
	if fqBadFloat(f.MaxShortGrossPct) || f.MaxShortGrossPct < 0 || f.MaxShortGrossPct > 100 {
		return fmt.Errorf("factor_quant max_short_gross_pct must be 0 or in (0,100]")
	}
	if f.AllowLive {
		if f.EffectiveLongStopPct() <= 0 {
			return fmt.Errorf("factor_quant allow_live requires long_stop_pct > 0")
		}
		if shortStop := f.EffectiveShortStopPct(); shortStop <= 0 || shortStop > 0.5 {
			return fmt.Errorf("factor_quant allow_live requires short_stop_pct in (0, 0.5]")
		}
		if f.EffectiveMaxDrawdownPct() <= 0 {
			return fmt.Errorf("factor_quant allow_live requires max_drawdown_pct > 0")
		}
		if f.EffectiveDailyLossPct() <= 0 {
			return fmt.Errorf("factor_quant allow_live requires daily_loss_pct > 0")
		}
		if f.EffectiveLeverage() > 5 {
			return fmt.Errorf("factor_quant allow_live requires leverage <= 5")
		}
	}
	return nil
}

func fqBadFloat(v float64) bool { return math.IsNaN(v) || math.IsInf(v, 0) }

// ============================================================================
// Durable rebalance state: the as_of of the last rebalance attempt, so a
// restart or config reload can never rebalance the same targets twice.
// ============================================================================

// FactorQuantState is one row per trader.
type FactorQuantState struct {
	AppliedDDScale float64 `gorm:"column:applied_dd_scale;not null;default:0"`
	PendingDDScale float64 `gorm:"column:pending_dd_scale;not null;default:0"`
	DDTrimTargets  string  `gorm:"column:dd_trim_targets;not null;default:''"`

	TraderID         string  `gorm:"column:trader_id;primaryKey" json:"trader_id"`
	LastAsOf         string  `gorm:"column:last_as_of;not null;default:''" json:"last_as_of"` // YYYY-MM-DD of the targets last rebalanced to
	LastRunID        string  `gorm:"column:last_run_id;default:''" json:"last_run_id"`
	LastRule         string  `gorm:"column:last_rule;default:''" json:"last_rule"`
	RebalanceAt      int64   `gorm:"column:rebalance_at;default:0" json:"rebalance_at"`    // Unix ms UTC
	LastSkipKey      string  `gorm:"column:last_skip_key;default:''" json:"last_skip_key"` // last skip reason already recorded (dedup across restarts)
	RetryAsOf        string  `gorm:"column:retry_as_of;not null;default:''" json:"retry_as_of"`
	RetryAttempts    int     `gorm:"column:retry_attempts;not null;default:0" json:"retry_attempts"`
	PeakEquity       float64 `gorm:"column:peak_equity;not null;default:0" json:"peak_equity"`
	DayStartDate     string  `gorm:"column:day_start_date;not null;default:''" json:"day_start_date"`
	DayStartEquity   float64 `gorm:"column:day_start_equity;not null;default:0" json:"day_start_equity"`
	HaltKind         string  `gorm:"column:halt_kind;not null;default:''" json:"halt_kind"`
	HaltDay          string  `gorm:"column:halt_day;not null;default:''" json:"halt_day"`
	HaltReason       string  `gorm:"column:halt_reason;not null;default:''" json:"halt_reason"`
	HaltedAt         int64   `gorm:"column:halted_at;not null;default:0" json:"halted_at"` // Unix ms UTC
	WarnActive       bool    `gorm:"column:warn_active;not null;default:false" json:"warn_active"`
	KillResetApplied string  `gorm:"column:kill_reset_applied;not null;default:''" json:"kill_reset_applied"`
	TakeProfitState  string  `gorm:"column:take_profit_state;not null;default:''" json:"take_profit_state"`
	UpdatedAt        int64   `gorm:"column:updated_at;default:0" json:"updated_at"` // Unix ms UTC
}

func (FactorQuantState) TableName() string { return "factor_quant_state" }

// FactorQuantStore persists FactorQuantState.
type FactorQuantStore struct {
	db *gorm.DB
}

func NewFactorQuantStore(db *gorm.DB) *FactorQuantStore { return &FactorQuantStore{db: db} }

func (s *FactorQuantStore) initTables() error { return s.db.AutoMigrate(&FactorQuantState{}) }

// Get returns the trader's state, or (nil, nil) when it never rebalanced.
func (s *FactorQuantStore) Get(traderID string) (*FactorQuantState, error) {
	var row FactorQuantState
	err := s.db.Where("trader_id = ?", traderID).First(&row).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &row, nil
}

// SetRebalanced records the as_of of a completed rebalance attempt.
func (s *FactorQuantStore) SetRebalanced(traderID, asOf, runID, rule string, at time.Time) error {
	now := time.Now().UTC().UnixMilli()
	row := &FactorQuantState{TraderID: traderID, LastAsOf: asOf, LastRunID: runID, LastRule: rule, RebalanceAt: at.UTC().UnixMilli(), UpdatedAt: now}
	return s.db.Clauses(clause.OnConflict{
		Columns:   []clause.Column{{Name: "trader_id"}},
		DoUpdates: clause.AssignmentColumns([]string{"last_as_of", "last_run_id", "last_rule", "rebalance_at", "updated_at"}),
	}).Create(row).Error
}

// SetSkipKey records the last skip reason already written to a decision record.
func (s *FactorQuantStore) SetSkipKey(traderID, key string) error {
	now := time.Now().UTC().UnixMilli()
	row := &FactorQuantState{TraderID: traderID, LastSkipKey: key, UpdatedAt: now}
	return s.db.Clauses(clause.OnConflict{
		Columns:   []clause.Column{{Name: "trader_id"}},
		DoUpdates: clause.AssignmentColumns([]string{"last_skip_key", "updated_at"}),
	}).Create(row).Error
}

// SetRetry records a pending retry; an empty asOf clears it.
func (s *FactorQuantStore) SetRetry(traderID, asOf string, attempts int) error {
	if asOf == "" {
		attempts = 0
	}
	row := &FactorQuantState{TraderID: traderID, RetryAsOf: asOf, RetryAttempts: attempts, UpdatedAt: time.Now().UTC().UnixMilli()}
	return s.db.Clauses(clause.OnConflict{
		Columns:   []clause.Column{{Name: "trader_id"}},
		DoUpdates: clause.AssignmentColumns([]string{"retry_as_of", "retry_attempts", "updated_at"}),
	}).Create(row).Error
}

// Risk setters only update their own columns, preserving rebalance/retry state.
func (s *FactorQuantStore) setRisk(row *FactorQuantState, columns ...string) error {
	row.UpdatedAt = time.Now().UTC().UnixMilli()
	return s.db.Clauses(clause.OnConflict{
		Columns:   []clause.Column{{Name: "trader_id"}},
		DoUpdates: clause.AssignmentColumns(append(columns, "updated_at")),
	}).Create(row).Error
}

func (s *FactorQuantStore) SetPeakEquity(traderID string, equity float64) error {
	return s.setRisk(&FactorQuantState{TraderID: traderID, PeakEquity: equity}, "peak_equity")
}

func (s *FactorQuantStore) SetDayStart(traderID, day string, equity float64) error {
	return s.setRisk(&FactorQuantState{TraderID: traderID, DayStartDate: day, DayStartEquity: equity}, "day_start_date", "day_start_equity")
}

func (s *FactorQuantStore) SetHalt(traderID, kind, day, reason string, haltedAt int64) error {
	return s.setRisk(&FactorQuantState{TraderID: traderID, HaltKind: kind, HaltDay: day, HaltReason: reason, HaltedAt: haltedAt},
		"halt_kind", "halt_day", "halt_reason", "halted_at")
}

func (s *FactorQuantStore) SetWarnActive(traderID string, active bool) error {
	return s.setRisk(&FactorQuantState{TraderID: traderID, WarnActive: active}, "warn_active")
}

func (s *FactorQuantStore) SetTakeProfitState(traderID, tpState string) error {
	return s.setRisk(&FactorQuantState{TraderID: traderID, TakeProfitState: tpState}, "take_profit_state")
}

// ApplyKillReset atomically records the ID with its new peak and warning state.
// The caller clears only a drawdown halt; a daily halt must survive a reset.
func (s *FactorQuantStore) ApplyKillReset(traderID, resetID string, equity float64, clearDrawdown bool) error {
	columns := []string{"peak_equity", "warn_active", "kill_reset_applied"}
	if clearDrawdown {
		columns = append(columns, "halt_kind", "halt_day", "halt_reason", "halted_at")
	}
	return s.setRisk(&FactorQuantState{TraderID: traderID, PeakEquity: equity, KillResetApplied: resetID}, columns...)
}
