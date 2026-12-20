package api

import (
	"net/http"
	"strconv"
	"strings"
	"sync"
	"time"

	"nofx/logger"
	"nofx/market"
	nofxstore "nofx/store"
	"nofx/trader"

	"github.com/gin-gonic/gin"
)

// handleTraderList Trader list
func (s *Server) handleTraderList(c *gin.Context) {
	userID := c.GetString("user_id")
	traders, err := s.store.Trader().List(userID)
	if err != nil {
		SafeInternalError(c, "Failed to get trader list", err)
		return
	}

	result := make([]map[string]interface{}, 0, len(traders))
	for _, trader := range traders {
		// Get real-time running status + runtime
		isRunning := trader.IsRunning
		runtimeMinutes := 0
		if at, err := s.traderManager.GetTrader(trader.ID); err == nil {
			status := at.GetStatus()
			if running, ok := status["is_running"].(bool); ok {
				isRunning = running
			}
			if rm, ok := status["runtime_minutes"].(int); ok {
				runtimeMinutes = rm
			}
		}

		// Last cycle count — lets the dashboard default to the trader with
		// the freshest activity instead of a stopped one at the top of the
		// list.
		cycles, _ := s.store.Decision().GetLastCycleNumber(trader.ID)

		// Get strategy name if strategy_id is set
		var strategyName string
		if trader.StrategyID != "" {
			if strategy, err := s.store.Strategy().Get(userID, trader.StrategyID); err == nil {
				strategyName = strategy.Name
			}
		}

		// Return complete AIModelID (e.g. "admin_deepseek"), don't truncate
		// Frontend needs complete ID to verify model exists (consistent with handleGetTraderConfig)
		result = append(result, map[string]interface{}{
			"trader_id":           trader.ID,
			"trader_name":         trader.Name,
			"ai_model":            trader.AIModelID, // Use complete ID
			"exchange_id":         trader.ExchangeID,
			"is_running":          isRunning,
			"cycles":              cycles,
			"runtime_minutes":     runtimeMinutes,
			"show_in_competition": trader.ShowInCompetition,
			"initial_balance":     trader.InitialBalance,
			"strategy_id":         trader.StrategyID,
			"strategy_name":       strategyName,
		})
	}

	c.JSON(http.StatusOK, result)
}

// handleGetTraderConfig Get trader detailed configuration
func (s *Server) handleGetTraderConfig(c *gin.Context) {
	userID := c.GetString("user_id")
	traderID := c.Param("id")

	if traderID == "" {
		c.JSON(http.StatusBadRequest, gin.H{"error": "Trader ID cannot be empty"})
		return
	}

	fullCfg, err := s.store.Trader().GetFullConfig(userID, traderID)
	if err != nil {
		SafeNotFound(c, "Trader config")
		return
	}
	traderConfig := fullCfg.Trader

	// Get real-time running status
	isRunning := traderConfig.IsRunning
	if at, err := s.traderManager.GetTrader(traderID); err == nil {
		status := at.GetStatus()
		if running, ok := status["is_running"].(bool); ok {
			isRunning = running
		}
	}

	// Return complete model ID without conversion, consistent with frontend model list
	aiModelID := traderConfig.AIModelID

	result := map[string]interface{}{
		"trader_id":             traderConfig.ID,
		"trader_name":           traderConfig.Name,
		"ai_model":              aiModelID,
		"exchange_id":           traderConfig.ExchangeID,
		"strategy_id":           traderConfig.StrategyID,
		"initial_balance":       traderConfig.InitialBalance,
		"scan_interval_minutes": traderConfig.ScanIntervalMinutes,
		"btc_eth_leverage":      traderConfig.BTCETHLeverage,
		"altcoin_leverage":      traderConfig.AltcoinLeverage,
		"trading_symbols":       traderConfig.TradingSymbols,
		"custom_prompt":         traderConfig.CustomPrompt,
		"override_base_prompt":  traderConfig.OverrideBasePrompt,
		"is_cross_margin":       traderConfig.IsCrossMargin,
		"use_ai500":             traderConfig.UseAI500,
		"use_oi_top":            traderConfig.UseOITop,
		"is_running":            isRunning,
	}

	c.JSON(http.StatusOK, result)
}

// handleStatus System status
func (s *Server) handleStatus(c *gin.Context) {
	_, traderID, err := s.getTraderFromQuery(c)
	if err != nil {
		SafeBadRequest(c, "Invalid trader ID")
		return
	}

	trader, err := s.traderManager.GetTrader(traderID)
	if err != nil {
		SafeNotFound(c, "Trader")
		return
	}

	status := trader.GetStatus()
	c.JSON(http.StatusOK, status)
}

func markStaleHeaders(c *gin.Context, stale bool, cachedAt time.Time) {
	if !stale {
		return
	}
	c.Header("X-NOFX-Stale", "1")
	if !cachedAt.IsZero() {
		c.Header("X-NOFX-Cached-At", cachedAt.UTC().Format(time.RFC3339))
	}
}

// handleRiskStatus returns the trader's program-enforced risk state for the
// dashboard (2026-10-07 review F1). Read-only.
func (s *Server) handleRiskStatus(c *gin.Context) {
	_, traderID, err := s.getTraderFromQuery(c)
	if err != nil {
		SafeBadRequest(c, "Invalid trader ID")
		return
	}
	tr, err := s.traderManager.GetTrader(traderID)
	if err != nil {
		SafeNotFound(c, "Trader")
		return
	}
	rs, stale, cachedAt, err := s.uiRiskStatusCache.get(
		c.Request.Context(),
		traderID,
		uiReadSoftWait,
		uiRiskStaleTTL,
		func(v trader.RiskStatus) bool { return !v.EquityUnknown && !v.PositionsUnknown },
		func() (trader.RiskStatus, error) {
			return tr.RiskStatus(), nil
		},
	)
	if err != nil {
		SafeInternalError(c, "Get risk status", err)
		return
	}
	markStaleHeaders(c, stale, cachedAt)
	c.JSON(http.StatusOK, rs)
}

// handleAccount Account information
func (s *Server) handleAccount(c *gin.Context) {
	_, traderID, err := s.getTraderFromQuery(c)
	if err != nil {
		SafeBadRequest(c, "Invalid trader ID")
		return
	}

	tr, err := s.traderManager.GetTrader(traderID)
	if err != nil {
		SafeNotFound(c, "Trader")
		return
	}

	logger.Infof("📊 Received account info request [%s]", tr.GetName())
	account, stale, cachedAt, err := s.uiAccountCache.get(
		c.Request.Context(),
		traderID,
		uiReadSoftWait,
		uiReadStaleTTL,
		nil,
		func() (map[string]interface{}, error) {
			return tr.GetAccountInfo()
		},
	)
	if err != nil {
		SafeInternalError(c, "Get account info", err)
		return
	}

	markStaleHeaders(c, stale, cachedAt)
	logger.Infof("✓ Returning account info [%s] (stale=%v): equity=%.2f, available=%.2f, pnl=%.2f (%.2f%%)",
		tr.GetName(),
		stale,
		account["total_equity"],
		account["available_balance"],
		account["total_pnl"],
		account["total_pnl_pct"])
	c.JSON(http.StatusOK, account)
}

var uiFetchOpenOrders = uiOpenOrdersFor

// attachPositionProtectionOrders enriches open positions with their resting
// exchange SL/TP/limit orders concurrently across unique symbols (bounded
// worker pool) so a trader with N positions pays ~1 RTT instead of N serial RTTs.
func attachPositionProtectionOrders(traderID string, tr *trader.AutoTrader, positions []map[string]interface{}) {
	if len(positions) == 0 || (tr != nil && (tr.IsStockStrategy() || tr.IsFactorQuantUSStrategy())) {
		return
	}
	seen := make(map[string]struct{}, len(positions))
	symbols := make([]string, 0, len(positions))
	for _, pos := range positions {
		symbol, _ := pos["symbol"].(string)
		if symbol == "" {
			continue
		}
		if _, ok := seen[symbol]; !ok {
			seen[symbol] = struct{}{}
			symbols = append(symbols, symbol)
		}
	}
	if len(symbols) == 0 {
		return
	}
	type orderFetchResult struct {
		orders []trader.OpenOrder
		err    error
	}
	results := make([]orderFetchResult, len(symbols))
	const positionsOrdersConcurrency = 6
	workers := len(symbols)
	if workers > positionsOrdersConcurrency {
		workers = positionsOrdersConcurrency
	}
	jobs := make(chan int)
	var wg sync.WaitGroup
	for w := 0; w < workers; w++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for idx := range jobs {
				orders, err := uiFetchOpenOrders(traderID, symbols[idx], tr)
				results[idx] = orderFetchResult{orders: orders, err: err}
			}
		}()
	}
	for i := range symbols {
		jobs <- i
	}
	close(jobs)
	wg.Wait()

	bySymbol := make(map[string]orderFetchResult, len(symbols))
	for i, sym := range symbols {
		bySymbol[sym] = results[i]
	}

	for _, pos := range positions {
		symbol, _ := pos["symbol"].(string)
		side, _ := pos["side"].(string)
		if symbol == "" {
			continue
		}
		res := bySymbol[symbol]
		if res.err != nil {
			// F17 (2026-10-01 review): a FAILED query used to `continue`,
			// which renders identically to "no protection orders" — the
			// frontend cannot distinguish 缺失 from 未知. Mark the position
			// with protection_error=true so the UI can show an explicit
			// unknown badge.
			logger.Warnf("⚠️ [positions] open orders query failed for %s: %v", symbol, res.err)
			pos["protection"] = map[string]interface{}{"protection_error": true}
			continue
		}
		protection := map[string]interface{}{}
		for _, o := range res.orders {
			// Hedge mode keys orders by positionSide; one-way mode reports
			// BOTH — accept both, plus the empty edge, so one-way accounts
			// still see their legs.
			if o.PositionSide != "" && !strings.EqualFold(o.PositionSide, side) && !strings.EqualFold(o.PositionSide, "BOTH") {
				continue
			}
			trigger := o.StopPrice
			if trigger <= 0 {
				trigger = o.Price
			}
			switch {
			case strings.Contains(o.Type, "STOP"):
				if trigger > 0 {
					protection["sl_price"] = trigger
				}
			case strings.Contains(o.Type, "TAKE_PROFIT"):
				if trigger > 0 {
					protection["tp_price"] = trigger
				}
			case o.Type == "LIMIT":
				if o.Price > 0 {
					protection["limit_price"] = o.Price
				}
			}
		}
		pos["protection"] = protection
	}
}

// handlePositions Position list
func (s *Server) handlePositions(c *gin.Context) {
	_, traderID, err := s.getTraderFromQuery(c)
	if err != nil {
		SafeBadRequest(c, "Invalid trader ID")
		return
	}

	tr, err := s.traderManager.GetTrader(traderID)
	if err != nil {
		SafeNotFound(c, "Trader")
		return
	}

	positions, stale, cachedAt, err := s.uiPositionsCache.get(
		c.Request.Context(),
		traderID,
		uiReadSoftWait,
		uiReadStaleTTL,
		nil,
		func() ([]map[string]interface{}, error) {
			posList, fetchErr := tr.GetPositions()
			if fetchErr != nil {
				return nil, fetchErr
			}
			// Attach each position's resting exchange orders (user request 09-27):
			// the SL/TP algo legs and any pending entry limit, read LIVE from the
			// exchange — the DB/memory echoes drift (09-13: the watchdog had to
			// reseed stops from exchange orders after a restart). Fail-open: a
			// failed order query renders the position without protection info
			// rather than failing the whole endpoint.
			attachPositionProtectionOrders(traderID, tr, posList)
			return posList, nil
		},
	)
	if err != nil {
		SafeInternalError(c, "Get positions", err)
		return
	}

	markStaleHeaders(c, stale, cachedAt)
	c.JSON(http.StatusOK, positions)
}

// handlePositionHistory Historical closed positions with statistics
func (s *Server) handlePositionHistory(c *gin.Context) {
	_, traderID, err := s.getTraderFromQuery(c)
	if err != nil {
		SafeBadRequest(c, "Invalid trader ID")
		return
	}

	trader, err := s.traderManager.GetTrader(traderID)
	if err != nil {
		SafeNotFound(c, "Trader")
		return
	}

	// Get optional query parameters
	limitStr := c.DefaultQuery("limit", "100")
	limit := 100
	if l, err := strconv.Atoi(limitStr); err == nil && l > 0 && l <= 500 {
		limit = l
	}

	// Get store
	store := trader.GetStore()
	if store == nil {
		c.JSON(http.StatusInternalServerError, gin.H{"error": "Store not available"})
		return
	}

	// Get closed positions
	positions, err := store.Position().GetClosedPositions(trader.GetID(), limit)
	if err != nil {
		SafeInternalError(c, "Get position history", err)
		return
	}

	partialCloses, pcErr := store.Position().GetPartialCloses(trader.GetID(), limit)
	if pcErr != nil {
		logger.Warnf("⚠️ [position-history] partial closes query failed for %s: %v", traderID, pcErr)
		partialCloses = nil
	}

	// Statistics are best-effort for the list itself, but a failing query must
	// not masquerade as "no data": it is logged and reported in stats_error.
	stats, symbolStats, directionStats, statsErrors := positionHistoryStats(store.Position(), trader.GetID(), trader.InitialBalance())

	resp := gin.H{
		"positions":       positions,
		"partial_closes":  partialCloses,
		"stats":           stats,
		"symbol_stats":    symbolStats,
		"direction_stats": directionStats,
	}
	if len(statsErrors) > 0 {
		resp["stats_error"] = statsErrors
	}
	if pcErr != nil {
		resp["partial_closes_error"] = pcErr.Error()
	}
	c.JSON(http.StatusOK, resp)
}

// positionHistoryStats runs the three history statistics queries. A failing
// query yields a nil result plus an entry in the returned error map (keyed by
// response field) instead of being silently discarded.
func positionHistoryStats(ps *nofxstore.PositionStore, traderID string, initialBalance float64) (*nofxstore.TraderStats, []nofxstore.SymbolStats, []nofxstore.DirectionStats, map[string]string) {
	statsErrors := map[string]string{}
	stats, err := ps.GetFullStats(traderID, initialBalance)
	if err != nil {
		logger.Warnf("⚠️ [position-history] stats query failed for %s: %v", traderID, err)
		statsErrors["stats"] = "statistics query failed"
		stats = nil
	}
	symbolStats, err := ps.GetSymbolStats(traderID, 10)
	if err != nil {
		logger.Warnf("⚠️ [position-history] symbol stats query failed for %s: %v", traderID, err)
		statsErrors["symbol_stats"] = "symbol statistics query failed"
		symbolStats = nil
	}
	directionStats, err := ps.GetDirectionStats(traderID)
	if err != nil {
		logger.Warnf("⚠️ [position-history] direction stats query failed for %s: %v", traderID, err)
		statsErrors["direction_stats"] = "direction statistics query failed"
		directionStats = nil
	}
	return stats, symbolStats, directionStats, statsErrors
}

// handleTrades Historical trades list
func (s *Server) handleTrades(c *gin.Context) {
	_, traderID, err := s.getTraderFromQuery(c)
	if err != nil {
		SafeBadRequest(c, "Invalid trader ID")
		return
	}

	trader, err := s.traderManager.GetTrader(traderID)
	if err != nil {
		SafeNotFound(c, "Trader")
		return
	}

	// Get optional query parameters
	symbol := c.Query("symbol")
	limitStr := c.DefaultQuery("limit", "100")
	limit := 100
	if l, err := strconv.Atoi(limitStr); err == nil && l > 0 && l <= 500 {
		limit = l
	}

	// Normalize symbol (add USDT suffix if not present)
	if symbol != "" {
		symbol = market.Normalize(symbol)
	}

	// Get trades from store
	store := trader.GetStore()
	if store == nil {
		c.JSON(http.StatusInternalServerError, gin.H{"error": "Store not available"})
		return
	}

	allTrades, err := store.Position().GetRecentTrades(trader.GetID(), limit)
	if err != nil {
		SafeInternalError(c, "Get trades", err)
		return
	}

	// Filter by symbol if specified
	if symbol != "" {
		var result []interface{}
		for _, trade := range allTrades {
			if trade.Symbol == symbol {
				result = append(result, trade)
			}
		}
		c.JSON(http.StatusOK, result)
		return
	}

	c.JSON(http.StatusOK, allTrades)
}

// handleOrders Order list (all orders including open, close, stop loss, take profit, etc.)
func (s *Server) handleOrders(c *gin.Context) {
	_, traderID, err := s.getTraderFromQuery(c)
	if err != nil {
		SafeBadRequest(c, "Invalid trader ID")
		return
	}

	trader, err := s.traderManager.GetTrader(traderID)
	if err != nil {
		SafeNotFound(c, "Trader")
		return
	}

	// Get optional query parameters
	symbol := c.Query("symbol")
	statusFilter := c.Query("status") // NEW, FILLED, CANCELED, etc.
	limitStr := c.DefaultQuery("limit", "100")
	limit := 100
	if l, err := strconv.Atoi(limitStr); err == nil && l > 0 {
		limit = l
	}

	// Normalize symbol (add USDT suffix if not present)
	if symbol != "" {
		symbol = market.Normalize(symbol)
	}

	// Get orders from store
	store := trader.GetStore()
	if store == nil {
		c.JSON(http.StatusInternalServerError, gin.H{"error": "Store not available"})
		return
	}

	// Get orders with filters applied at database level
	orders, err := store.Order().GetTraderOrdersFiltered(trader.GetID(), symbol, statusFilter, limit)
	if err != nil {
		SafeInternalError(c, "Get orders", err)
		return
	}

	c.JSON(http.StatusOK, orders)
}

// handleOrderFills Order fill details (all fills for a specific order)
func (s *Server) handleOrderFills(c *gin.Context) {
	orderIDStr := c.Param("id")
	orderID, err := strconv.ParseInt(orderIDStr, 10, 64)
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": "Invalid order ID"})
		return
	}

	_, traderID, err := s.getTraderFromQuery(c)
	if err != nil {
		SafeBadRequest(c, "Invalid trader ID")
		return
	}

	trader, err := s.traderManager.GetTrader(traderID)
	if err != nil {
		SafeNotFound(c, "Trader")
		return
	}

	store := trader.GetStore()
	if store == nil {
		c.JSON(http.StatusInternalServerError, gin.H{"error": "Store not available"})
		return
	}

	// Get fills for this order — scoped to the caller's trader: order IDs
	// are sequential, an unscoped query let any authed user enumerate other
	// users' fills by ID guessing (2026-09-25 P2).
	fills, err := store.Order().GetOrderFillsForTrader(orderID, traderID)
	if err != nil {
		SafeInternalError(c, "Get order fills", err)
		return
	}

	c.JSON(http.StatusOK, fills)
}

// handleOpenOrders Get open orders (pending SL/TP) from exchange
func (s *Server) handleOpenOrders(c *gin.Context) {
	_, traderID, err := s.getTraderFromQuery(c)
	if err != nil {
		SafeBadRequest(c, "Invalid trader ID")
		return
	}

	trader, err := s.traderManager.GetTrader(traderID)
	if err != nil {
		SafeNotFound(c, "Trader")
		return
	}

	// Get symbol parameter (required for exchange query)
	symbol := c.Query("symbol")
	if symbol == "" {
		c.JSON(http.StatusBadRequest, gin.H{"error": "symbol parameter is required"})
		return
	}

	// Normalize symbol
	symbol = market.Normalize(symbol)

	// Get open orders from exchange
	openOrders, err := uiOpenOrdersFor(traderID, symbol, trader)
	if err != nil {
		SafeInternalError(c, "Get open orders", err)
		return
	}

	c.JSON(http.StatusOK, openOrders)
}
