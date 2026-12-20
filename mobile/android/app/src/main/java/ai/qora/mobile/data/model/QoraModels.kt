package ai.qora.mobile.data.model

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonObject

@Serializable
data class HealthResponse(
    val status: String = "",
    val time: String = "",
)

@Serializable
data class LoginRequest(
    val email: String,
    val password: String,
)

@Serializable
data class LoginResponse(
    val token: String = "",
    @SerialName("user_id") val userId: String = "",
    val email: String = "",
    val message: String = "",
)

@Serializable
data class TraderSummary(
    @SerialName("trader_id") val traderId: String = "",
    @SerialName("trader_name") val traderName: String = "",
    @SerialName("ai_model") val aiModel: String = "",
    @SerialName("exchange_id") val exchangeId: String = "",
    @SerialName("is_running") val isRunning: Boolean = false,
    val cycles: Int = 0,
    @SerialName("runtime_minutes") val runtimeMinutes: Int = 0,
    @SerialName("show_in_competition") val showInCompetition: Boolean = false,
    @SerialName("initial_balance") val initialBalance: Double = 0.0,
    @SerialName("strategy_id") val strategyId: String = "",
    @SerialName("strategy_name") val strategyName: String = "",
)

@Serializable
data class AccountInfo(
    @SerialName("total_equity") val totalEquity: Double = 0.0,
    @SerialName("wallet_balance") val walletBalance: Double = 0.0,
    @SerialName("unrealized_profit") val unrealizedProfit: Double = 0.0,
    @SerialName("available_balance") val availableBalance: Double = 0.0,
    @SerialName("total_pnl") val totalPnl: Double = 0.0,
    @SerialName("total_pnl_pct") val totalPnlPct: Double = 0.0,
    @SerialName("initial_balance") val initialBalance: Double = 0.0,
    @SerialName("daily_pnl") val dailyPnl: Double = 0.0,
    @SerialName("position_count") val positionCount: Int = 0,
    @SerialName("margin_used") val marginUsed: Double = 0.0,
    @SerialName("margin_used_pct") val marginUsedPct: Double = 0.0,
    val paper: Boolean? = null,
)

@Serializable
data class PositionProtection(
    @SerialName("sl_price") val slPrice: Double? = null,
    @SerialName("tp_price") val tpPrice: Double? = null,
    @SerialName("limit_price") val limitPrice: Double? = null,
    @SerialName("protection_error") val protectionError: Boolean? = null,
)

@Serializable
data class OpenPosition(
    val symbol: String = "",
    val side: String = "",
    @SerialName("entry_price") val entryPrice: Double = 0.0,
    @SerialName("mark_price") val markPrice: Double = 0.0,
    val quantity: Double = 0.0,
    val leverage: Double = 1.0,
    @SerialName("unrealized_pnl") val unrealizedPnl: Double = 0.0,
    @SerialName("unrealized_pnl_pct") val unrealizedPnlPct: Double = 0.0,
    @SerialName("liquidation_price") val liquidationPrice: Double = 0.0,
    @SerialName("margin_used") val marginUsed: Double = 0.0,
    @SerialName("market_value") val marketValue: Double? = null,
    val paper: Boolean? = null,
    val protection: PositionProtection? = null,
)

@Serializable
data class ClosedPositionRecord(
    val id: Long = 0L,
    @SerialName("trader_id") val traderId: String = "",
    @SerialName("exchange_id") val exchangeId: String = "",
    @SerialName("exchange_type") val exchangeType: String = "",
    val symbol: String = "",
    val side: String = "",
    @SerialName("entry_quantity") val entryQuantity: Double = 0.0,
    val quantity: Double = 0.0,
    @SerialName("entry_price") val entryPrice: Double = 0.0,
    @SerialName("entry_time") val entryTime: Long = 0L,
    @SerialName("exit_price") val exitPrice: Double = 0.0,
    @SerialName("exit_time") val exitTime: Long = 0L,
    @SerialName("realized_pnl") val realizedPnl: Double = 0.0,
    val fee: Double = 0.0,
    @SerialName("funding_fee") val fundingFee: Double = 0.0,
    @SerialName("net_pnl") val netPnl: Double = 0.0,
    @SerialName("funding_unallocated") val fundingUnallocated: Boolean = false,
    val leverage: Int = 1,
    val status: String = "",
    @SerialName("close_reason") val closeReason: String = "",
    val source: String = "",
    @SerialName("ai_managed") val aiManaged: Boolean = false,
    @SerialName("initial_stop_loss") val initialStopLoss: Double = 0.0,
    @SerialName("exit_mode") val exitMode: String = "",
    @SerialName("mae_pct") val maePct: Double = 0.0,
    @SerialName("mfe_pct") val mfePct: Double = 0.0,
    @SerialName("mae_r") val maeR: Double = 0.0,
    @SerialName("mfe_r") val mfeR: Double = 0.0,
)

@Serializable
data class PartialCloseRecord(
    val id: Long = 0L,
    val symbol: String = "",
    val side: String = "",
    @SerialName("entry_price") val entryPrice: Double = 0.0,
    @SerialName("exit_price") val exitPrice: Double = 0.0,
    @SerialName("entry_quantity") val entryQuantity: Double = 0.0,
    @SerialName("remaining_quantity") val remainingQuantity: Double = 0.0,
    @SerialName("closed_quantity") val closedQuantity: Double = 0.0,
    @SerialName("realized_pnl") val realizedPnl: Double = 0.0,
    val fee: Double = 0.0,
    @SerialName("net_pnl") val netPnl: Double = 0.0,
    @SerialName("updated_at") val updatedAt: String = "",
)

@Serializable
data class TraderStats(
    @SerialName("total_trades") val totalTrades: Int = 0,
    @SerialName("win_trades") val winTrades: Int = 0,
    @SerialName("loss_trades") val lossTrades: Int = 0,
    @SerialName("win_rate") val winRate: Double = 0.0,
    @SerialName("profit_factor") val profitFactor: Double = 0.0,
    @SerialName("sharpe_ratio") val sharpeRatio: Double = 0.0,
    @SerialName("total_pnl") val totalPnl: Double = 0.0,
    @SerialName("total_fee") val totalFee: Double = 0.0,
    @SerialName("total_funding") val totalFunding: Double = 0.0,
    @SerialName("total_net_pnl") val totalNetPnl: Double = 0.0,
    @SerialName("unallocated_funding") val unallocatedFunding: Double = 0.0,
    @SerialName("unallocated_funding_count") val unallocatedFundingCount: Int = 0,
    @SerialName("total_win") val totalWin: Double = 0.0,
    @SerialName("total_loss") val totalLoss: Double = 0.0,
    @SerialName("avg_win") val avgWin: Double = 0.0,
    @SerialName("avg_loss") val avgLoss: Double = 0.0,
    @SerialName("max_drawdown_pct") val maxDrawdownPct: Double = 0.0,
    @SerialName("max_drawdown_basis") val maxDrawdownBasis: String = "",
    @SerialName("max_drawdown_peak_at") val maxDrawdownPeakAt: String? = null,
    @SerialName("max_drawdown_trough_at") val maxDrawdownTroughAt: String? = null,
    @SerialName("max_drawdown_peak_equity") val maxDrawdownPeakEquity: Double = 0.0,
    @SerialName("max_drawdown_trough_equity") val maxDrawdownTroughEquity: Double = 0.0,
    @SerialName("window_days") val windowDays: Int = 0,
)

@Serializable
data class SymbolStats(
    val symbol: String = "",
    @SerialName("total_trades") val totalTrades: Int = 0,
    @SerialName("win_trades") val winTrades: Int = 0,
    @SerialName("win_rate") val winRate: Double = 0.0,
    @SerialName("total_pnl") val totalPnl: Double = 0.0,
    @SerialName("avg_pnl") val avgPnl: Double = 0.0,
    @SerialName("avg_hold_mins") val avgHoldMins: Double = 0.0,
)

@Serializable
data class DirectionStats(
    val side: String = "",
    @SerialName("trade_count") val tradeCount: Int = 0,
    @SerialName("win_rate") val winRate: Double = 0.0,
    @SerialName("total_pnl") val totalPnl: Double = 0.0,
    @SerialName("avg_pnl") val avgPnl: Double = 0.0,
)

@Serializable
data class PositionHistoryResponse(
    val positions: List<ClosedPositionRecord> = emptyList(),
    @SerialName("partial_closes") val partialCloses: List<PartialCloseRecord> = emptyList(),
    val stats: TraderStats? = null,
    @SerialName("symbol_stats") val symbolStats: List<SymbolStats> = emptyList(),
    @SerialName("direction_stats") val directionStats: List<DirectionStats> = emptyList(),
    @SerialName("partial_closes_error") val partialClosesError: String? = null,
    @SerialName("stats_error") val statsError: Map<String, String> = emptyMap(),
)

@Serializable
data class FactorQuantTick(
    val at: String = "",
    val code: String = "",
    val message: String = "",
    val equity: Double = 0.0,
)

@Serializable
data class FactorQuantRegimeStatus(
    val state: String = "",
    val benchmark: String = "",
    @SerialName("as_of") val asOf: String = "",
    val close: Double = 0.0,
    val ema20: Double = 0.0,
    val ema50: Double = 0.0,
    @SerialName("long_count") val longCount: Int = 0,
    @SerialName("short_count") val shortCount: Int = 0,
    @SerialName("long_gross") val longGross: Double = 0.0,
    @SerialName("short_gross") val shortGross: Double = 0.0,
    @SerialName("mega_large_gross") val megaLargeGross: Double = 0.0,
    @SerialName("mid_small_gross") val midSmallGross: Double = 0.0,
    @SerialName("size_tier_filter") val sizeTierFilter: String = "",
    @SerialName("tilt_enabled") val tiltEnabled: Boolean = false,
    val applied: Boolean = false,
    val reason: String = "",
)

@Serializable
data class FactorQuantRunStatus(
    @SerialName("tick_interval_sec") val tickIntervalSec: Int = 0,
    @SerialName("last_tick") val lastTick: FactorQuantTick? = null,
    @SerialName("recent_ticks") val recentTicks: List<FactorQuantTick> = emptyList(),
    @SerialName("targets_as_of") val targetsAsOf: String = "",
    @SerialName("targets_status") val targetsStatus: String = "",
    @SerialName("targets_rule") val targetsRule: String = "",
    val horizon: Int = 0,
    @SerialName("last_rebalance_as_of") val lastRebalanceAsOf: String = "",
    @SerialName("last_rebalance_at") val lastRebalanceAt: String? = null,
    @SerialName("next_eligible_as_of") val nextEligibleAsOf: String = "",
    @SerialName("last_rolling_as_of") val lastRollingAsOf: String = "",
    @SerialName("drawdown_scale") val drawdownScale: Double = 0.0,
    @SerialName("retry_as_of") val retryAsOf: String = "",
    @SerialName("retry_attempts") val retryAttempts: Int = 0,
    val regime: FactorQuantRegimeStatus? = null,
)

@Serializable
data class LossStreakBan(
    val symbol: String = "",
    val until: String = "",
)

@Serializable
data class PendingStatus(
    val symbol: String = "",
    val side: String = "",
    val price: Double = 0.0,
    val quantity: Double = 0.0,
    @SerialName("stop_loss") val stopLoss: Double = 0.0,
    @SerialName("take_profit") val takeProfit: Double = 0.0,
    @SerialName("placed_at") val placedAt: String = "",
    @SerialName("filled_qty") val filledQty: Double = 0.0,
)

@Serializable
data class PositionRStatus(
    val symbol: String = "",
    val side: String = "",
    @SerialName("entry_price") val entryPrice: Double = 0.0,
    @SerialName("mark_price") val markPrice: Double = 0.0,
    @SerialName("initial_stop") val initialStop: Double = 0.0,
    @SerialName("current_stop") val currentStop: Double = 0.0,
    @SerialName("current_r") val currentR: Double = 0.0,
    @SerialName("stop_locked_r") val stopLockedR: Double = 0.0,
    @SerialName("exit_mode") val exitMode: String = "",
    @SerialName("ai_managed") val aiManaged: Boolean = false,
    @SerialName("has_initial_stop") val hasInitialStop: Boolean = false,
)

@Serializable
data class RiskStatus(
    @SerialName("equity_unknown") val equityUnknown: Boolean = false,
    @SerialName("positions_unknown") val positionsUnknown: Boolean = false,
    @SerialName("generated_at") val generatedAt: String = "",
    val equity: Double = 0.0,
    @SerialName("day_start_equity") val dayStartEquity: Double = 0.0,
    @SerialName("daily_loss_pct") val dailyLossPct: Double = 0.0,
    @SerialName("daily_loss_cap_pct") val dailyLossCapPct: Double = 0.0,
    @SerialName("daily_halted") val dailyHalted: Boolean = false,
    @SerialName("daily_halt_unknown") val dailyHaltUnknown: Boolean = false,
    @SerialName("initial_balance") val initialBalance: Double = 0.0,
    @SerialName("account_drawdown_pct") val accountDrawdownPct: Double = 0.0,
    @SerialName("account_drawdown_cap_pct") val accountDrawdownCapPct: Double = 0.0,
    @SerialName("account_drawdown_basis") val accountDrawdownBasis: String = "",
    @SerialName("account_peak_equity") val accountPeakEquity: Double = 0.0,
    @SerialName("account_drawdown_unknown") val accountDrawdownUnknown: Boolean = false,
    @SerialName("account_breaker_active") val accountBreakerActive: Boolean = false,
    @SerialName("reduce_only") val reduceOnly: Boolean = false,
    @SerialName("protection_fault") val protectionFault: String? = null,
    @SerialName("loss_streak_enabled") val lossStreakEnabled: Boolean = false,
    @SerialName("loss_streak_max") val lossStreakMax: Int = 0,
    @SerialName("loss_streak_bans") val lossStreakBans: List<LossStreakBan> = emptyList(),
    @SerialName("pending_entries") val pendingEntries: List<PendingStatus> = emptyList(),
    val positions: List<PositionRStatus> = emptyList(),
    @SerialName("factor_quant") val factorQuant: FactorQuantRunStatus? = null,
)

@Serializable
data class EquityPoint(
    val timestamp: String = "",
    @SerialName("total_equity") val totalEquity: Double = 0.0,
    @SerialName("available_balance") val availableBalance: Double = 0.0,
    @SerialName("total_pnl") val totalPnl: Double = 0.0,
    @SerialName("total_pnl_pct") val totalPnlPct: Double = 0.0,
    @SerialName("position_count") val positionCount: Int = 0,
    @SerialName("margin_used_pct") val marginUsedPct: Double = 0.0,
)

@Serializable
data class FundsAmounts(
    @SerialName("initial_balance") val initialBalance: Double = 0.0,
    @SerialName("current_equity") val currentEquity: Double = 0.0,
    @SerialName("unrealized_pnl") val unrealizedPnl: Double = 0.0,
    @SerialName("net_transfers") val netTransfers: Double = 0.0,
    @SerialName("trading_pnl") val tradingPnl: Double = 0.0,
    val fees: Double = 0.0,
    val funding: Double = 0.0,
    @SerialName("other_income") val otherIncome: Double = 0.0,
    @SerialName("pre_snapshot_pnl") val preSnapshotPnl: Double = 0.0,
    val unexplained: Double = 0.0,
    @SerialName("adjusted_pnl") val adjustedPnl: Double = 0.0,
    @SerialName("adjusted_return_pct") val adjustedReturnPct: Double = 0.0,
    @SerialName("raw_return_pct") val rawReturnPct: Double = 0.0,
)

@Serializable
data class FundsAccount(
    @SerialName("trader_id") val traderId: String = "",
    val name: String = "",
    val kind: String = "",
    val exchange: String = "",
    @SerialName("initial_balance") val initialBalance: Double = 0.0,
    @SerialName("current_equity") val currentEquity: Double = 0.0,
    @SerialName("unrealized_pnl") val unrealizedPnl: Double = 0.0,
    @SerialName("net_transfers") val netTransfers: Double = 0.0,
    @SerialName("trading_pnl") val tradingPnl: Double = 0.0,
    val fees: Double = 0.0,
    val funding: Double = 0.0,
    @SerialName("other_income") val otherIncome: Double = 0.0,
    @SerialName("pre_snapshot_pnl") val preSnapshotPnl: Double = 0.0,
    val unexplained: Double = 0.0,
    @SerialName("adjusted_pnl") val adjustedPnl: Double = 0.0,
    @SerialName("adjusted_return_pct") val adjustedReturnPct: Double = 0.0,
    @SerialName("raw_return_pct") val rawReturnPct: Double = 0.0,
    @SerialName("first_date") val firstDate: String = "",
    @SerialName("last_date") val lastDate: String = "",
    val sources: List<String> = emptyList(),
    val warnings: List<String> = emptyList(),
)

@Serializable
data class FundsDaily(
    val date: String = "",
    @SerialName("trader_id") val traderId: String = "",
    val name: String = "",
    @SerialName("open_equity") val openEquity: Double = 0.0,
    @SerialName("close_equity") val closeEquity: Double = 0.0,
    @SerialName("delta_equity") val deltaEquity: Double = 0.0,
    @SerialName("trading_pnl") val tradingPnl: Double = 0.0,
    val fees: Double = 0.0,
    val funding: Double = 0.0,
    @SerialName("other_income") val otherIncome: Double = 0.0,
    @SerialName("unrealized_change") val unrealizedChange: Double = 0.0,
    @SerialName("net_transfer") val netTransfer: Double = 0.0,
    @SerialName("transfer_source") val transferSource: String = "",
    val unexplained: Double = 0.0,
)

@Serializable
data class FundsFlow(
    val id: String = "",
    val time: String = "",
    val date: String = "",
    @SerialName("trader_id") val traderId: String = "",
    val name: String = "",
    val amount: Double = 0.0,
    val type: String = "",
    val source: String = "",
    val confirmed: Boolean = false,
    val note: String = "",
)

@Serializable
data class FundsOverview(
    @SerialName("generated_at") val generatedAt: String = "",
    val tz: String = "",
    val days: Int = 90,
    val totals: FundsAmounts = FundsAmounts(),
    val accounts: List<FundsAccount> = emptyList(),
    val daily: List<FundsDaily> = emptyList(),
    @SerialName("daily_total") val dailyTotal: List<FundsDaily> = emptyList(),
    val flows: List<FundsFlow> = emptyList(),
)

@Serializable
data class CandidateVerdict(
    val symbol: String = "",
    val status: String = "",
    @SerialName("long_failed") val longFailed: List<String> = emptyList(),
    @SerialName("short_failed") val shortFailed: List<String> = emptyList(),
    val reason: String = "",
)

@Serializable
data class AccountSnapshot(
    @SerialName("total_balance") val totalBalance: Double = 0.0,
    @SerialName("available_balance") val availableBalance: Double = 0.0,
    @SerialName("total_unrealized_profit") val totalUnrealizedProfit: Double = 0.0,
    @SerialName("position_count") val positionCount: Int = 0,
    @SerialName("margin_used_pct") val marginUsedPct: Double = 0.0,
    @SerialName("initial_balance") val initialBalance: Double = 0.0,
)

@Serializable
data class PositionSnapshot(
    val symbol: String = "",
    val side: String = "",
    @SerialName("position_amt") val positionAmt: Double = 0.0,
    @SerialName("entry_price") val entryPrice: Double = 0.0,
    @SerialName("mark_price") val markPrice: Double = 0.0,
    @SerialName("unrealized_profit") val unrealizedProfit: Double = 0.0,
    val leverage: Double = 1.0,
    @SerialName("liquidation_price") val liquidationPrice: Double = 0.0,
)

@Serializable
data class DecisionAction(
    @SerialName("entry_mode") val entryMode: String = "",
    val action: String = "",
    val symbol: String = "",
    val quantity: Double = 0.0,
    val leverage: Int = 0,
    val price: Double = 0.0,
    @SerialName("stop_loss") val stopLoss: Double = 0.0,
    @SerialName("take_profit") val takeProfit: Double = 0.0,
    val confidence: Int = 0,
    val reasoning: String = "",
    @SerialName("order_id") val orderId: Long = 0L,
    @SerialName("entry_order_id") val entryOrderId: String = "",
    val timestamp: String = "",
    val success: Boolean = false,
    val error: String = "",
    @SerialName("entry_path") val entryPath: String = "",
)

@Serializable
data class DecisionRecord(
    val id: Long = 0L,
    @SerialName("trader_id") val traderId: String = "",
    @SerialName("cycle_number") val cycleNumber: Int = 0,
    val timestamp: String = "",
    @SerialName("system_prompt") val systemPrompt: String = "",
    @SerialName("input_prompt") val inputPrompt: String = "",
    @SerialName("cot_trace") val cotTrace: String = "",
    @SerialName("decision_json") val decisionJson: String = "",
    @SerialName("raw_response") val rawResponse: String = "",
    @SerialName("candidate_coins") val candidateCoins: List<String> = emptyList(),
    @SerialName("candidate_verdicts") val candidateVerdicts: List<CandidateVerdict> = emptyList(),
    @SerialName("execution_log") val executionLog: List<String> = emptyList(),
    val success: Boolean = false,
    @SerialName("error_message") val errorMessage: String = "",
    @SerialName("ai_request_duration_ms") val aiRequestDurationMs: Long = 0L,
    @SerialName("config_hash") val configHash: String = "",
    @SerialName("account_state") val accountState: AccountSnapshot = AccountSnapshot(),
    val positions: List<PositionSnapshot> = emptyList(),
    val decisions: List<DecisionAction> = emptyList(),
)

@Serializable
data class TelegramPushItem(
    val id: Long = 0L,
    val kind: String = "",
    val title: String = "",
    val body: String = "",
    val status: String = "",
    val error: String? = null,
    @SerialName("created_at") val createdAt: String = "",
)

@Serializable
data class TelegramHistoryResponse(
    val days: Int = 7,
    val items: List<TelegramPushItem> = emptyList(),
)

@Serializable
data class FactorMiningOverview(
    val status: JsonObject? = null,
    val zoo: JsonObject? = null,
    val ensemble: JsonObject? = null,
    val qlib: JsonObject? = null,
    val errors: JsonObject? = null,
)

@Serializable
data class PromotionLifecycleResponse(
    @SerialName("lifecycle_status") val lifecycleStatus: JsonObject? = null,
    @SerialName("fq_report") val fqReport: JsonObject? = null,
    @SerialName("fq_pairs") val fqPairs: JsonObject? = null,
)

@Serializable
data class CodeReviewFindings(
    val total: Int? = null,
    val high: Int? = null,
    val medium: Int? = null,
    val low: Int? = null,
    val info: Int? = null,
    val scheme: String = "",
)

@Serializable
data class CodeReviewResolution(
    val status: String = "",
    val fixed: Int? = null,
    val rejected: Int? = null,
    val open: Int? = null,
)

@Serializable
data class CodeReviewDoc(
    val path: String = "",
    val title: String = "",
    val role: String = "",
)

@Serializable
data class CodeReviewEntry(
    val id: String = "",
    val date: String = "",
    val title: String = "",
    @SerialName("title_en") val titleEn: String = "",
    val kind: String = "",
    val scope: List<String> = emptyList(),
    @SerialName("baseline_commit") val baselineCommit: String = "",
    val summary: String = "",
    val findings: CodeReviewFindings? = null,
    val resolution: CodeReviewResolution? = null,
    val commits: List<String> = emptyList(),
    val prs: List<Int> = emptyList(),
    val docs: List<CodeReviewDoc> = emptyList(),
)

@Serializable
data class CodeReviewsResponse(
    val version: Int = 0,
    @SerialName("updated_at") val updatedAt: String = "",
    @SerialName("repo_url") val repoUrl: String = "",
    val reviews: List<CodeReviewEntry> = emptyList(),
)

@Serializable
data class ClosePositionRequest(
    val symbol: String,
    val side: String,
)

@Serializable
data class ActionMessageResponse(
    val message: String = "",
    val error: String = "",
)

@Serializable
private data class ErrorEnvelope(
    val error: String = "",
    val message: String = "",
) {
    fun bestMessage(): String = error.ifBlank { message }
}

data class ApiResult<T>(
    val data: T,
    val isStale: Boolean = false,
    val cachedAt: String? = null,
)

class QoraApiException(
    override val message: String,
    val statusCode: Int? = null,
    cause: Throwable? = null,
) : Exception(message, cause)

fun parseApiErrorBody(raw: String): String {
    if (raw.isBlank()) return ""
    return runCatching {
        kotlinx.serialization.json.Json { ignoreUnknownKeys = true }
            .decodeFromString<ErrorEnvelope>(raw)
            .bestMessage()
    }.getOrDefault("")
}
