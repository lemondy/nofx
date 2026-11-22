package api

import (
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"nofx/kernel"
	"nofx/logger"
	"nofx/market"
	"nofx/mcp"
	_ "nofx/mcp/provider"
	"nofx/store"
	"time"

	"github.com/gin-gonic/gin"
	"github.com/google/uuid"
)

// validateStrategyConfig validates strategy configuration and returns warnings
func validateStrategyConfig(config *store.StrategyConfig) []string {
	var warnings []string

	// US-stock strategies have their own config; the crypto NofxOS checks
	// below do not apply. Hard errors are rejected earlier by
	// StrategyConfig.Validate — what is reported here is non-fatal.
	if config.StrategyType == store.StrategyTypeUSStock {
		sc := config.StockConfig
		if err := sc.Validate(); err != nil {
			warnings = append(warnings, "US stock config invalid: "+err.Error())
			return warnings
		}
		if !sc.IsPaper() {
			warnings = append(warnings, "US stock strategy is in LIVE mode: orders will be placed on the Binance spot account.")
		}
		if sc.AllowPreMarket() || sc.AllowAfterHours() {
			warnings = append(warnings, "Pre-market / after-hours opens are enabled: bStock liquidity is thin and may diverge from the underlying stock.")
		}
		if sc.EffectiveMaxDivergencePct() < 0 {
			warnings = append(warnings, "Divergence guard is disabled: opens will not be blocked when bStock deviates from the underlying stock.")
		}
		return warnings
	}

	// factor_quant is programmatic (no LLM, no NofxOS); hard errors are
	// rejected earlier by StrategyConfig.Validate.
	if config.StrategyType == store.StrategyTypeFactorQuant {
		if err := config.FactorQuantConfig.Validate(); err != nil {
			warnings = append(warnings, "Factor quant config invalid: "+err.Error())
		} else if config.FactorQuantConfig != nil && config.FactorQuantConfig.AllowLive {
			warnings = append(warnings, fmt.Sprintf("Factor quant (%s) strategy is in LIVE mode: orders will be placed on the live Binance Futures account.", config.FactorQuantConfig.Market))
		}
		return warnings
	}

	// Validate NofxOS API key if any NofxOS feature is enabled
	if (config.Indicators.EnableQuantData || config.Indicators.EnableOIRanking ||
		config.Indicators.EnableNetFlowRanking || config.Indicators.EnablePriceRanking) &&
		config.Indicators.NofxOSAPIKey == "" {
		warnings = append(warnings, "NofxOS API key is not configured. NofxOS data sources may not work properly.")
	}

	return warnings
}

// handleEstimateTokens estimates token usage for a strategy config (no auth required, pure computation)
func (s *Server) handleEstimateTokens(c *gin.Context) {
	var req struct {
		Config store.StrategyConfig `json:"config" binding:"required"`
	}
	if err := c.ShouldBindJSON(&req); err != nil {
		SafeBadRequest(c, "Invalid request parameters")
		return
	}

	estimate := req.Config.EstimateTokens()
	c.JSON(http.StatusOK, estimate)
}

// handlePublicStrategies Get public strategies for strategy market (no auth required)
func (s *Server) handlePublicStrategies(c *gin.Context) {
	strategies, err := s.store.Strategy().ListPublic()
	if err != nil {
		SafeInternalError(c, "Failed to get public strategies", err)
		return
	}

	// Convert to frontend format with visibility control
	result := make([]gin.H, 0, len(strategies))
	for _, st := range strategies {
		item := gin.H{
			"id":             st.ID,
			"name":           st.Name,
			"description":    st.Description,
			"author_email":   "", // Will be filled if we have user info
			"is_public":      st.IsPublic,
			"config_visible": st.ConfigVisible,
			"created_at":     st.CreatedAt,
			"updated_at":     st.UpdatedAt,
		}

		// Only include config if config_visible is true
		if st.ConfigVisible {
			var config store.StrategyConfig
			json.Unmarshal([]byte(st.Config), &config)
			// F9 (2026-10-01 review): this endpoint is UNAUTHENTICATED —
			// strip credentials (API keys, source auth headers, tokened
			// URLs) before serving. Owners keep the real values via their
			// authenticated endpoints.
			config.SanitizeCredentials()
			item["config"] = config
		}

		result = append(result, item)
	}

	c.JSON(http.StatusOK, gin.H{
		"strategies": result,
	})
}

// handleGetStrategies Get strategy list
func (s *Server) handleGetStrategies(c *gin.Context) {
	userID := c.GetString("user_id")
	if userID == "" {
		c.JSON(http.StatusUnauthorized, gin.H{"error": "Unauthorized"})
		return
	}

	strategies, err := s.store.Strategy().List(userID)
	if err != nil {
		SafeInternalError(c, "Failed to get strategy list", err)
		return
	}

	// Convert to frontend format
	result := make([]gin.H, 0, len(strategies))
	for _, st := range strategies {
		var config store.StrategyConfig
		json.Unmarshal([]byte(st.Config), &config)

		result = append(result, gin.H{
			"id":             st.ID,
			"name":           st.Name,
			"description":    st.Description,
			"is_active":      st.IsActive,
			"is_default":     st.IsDefault,
			"is_public":      st.IsPublic,
			"config_visible": st.ConfigVisible,
			"config":         config,
			"created_at":     st.CreatedAt,
			"updated_at":     st.UpdatedAt,
		})
	}

	c.JSON(http.StatusOK, gin.H{
		"strategies": result,
	})
}

// handleGetStrategy Get single strategy
func (s *Server) handleGetStrategy(c *gin.Context) {
	userID := c.GetString("user_id")
	strategyID := c.Param("id")

	if userID == "" {
		c.JSON(http.StatusUnauthorized, gin.H{"error": "Unauthorized"})
		return
	}

	strategy, err := s.store.Strategy().Get(userID, strategyID)
	if err != nil {
		c.JSON(http.StatusNotFound, gin.H{"error": "Strategy not found"})
		return
	}

	var config store.StrategyConfig
	json.Unmarshal([]byte(strategy.Config), &config)

	c.JSON(http.StatusOK, gin.H{
		"id":          strategy.ID,
		"name":        strategy.Name,
		"description": strategy.Description,
		"is_active":   strategy.IsActive,
		"is_default":  strategy.IsDefault,
		"config":      config,
		"created_at":  strategy.CreatedAt,
		"updated_at":  strategy.UpdatedAt,
	})
}

// handleCreateStrategy Create strategy.
// If "config" is omitted from the request body, the system default config is used automatically.
func (s *Server) handleCreateStrategy(c *gin.Context) {
	userID := c.GetString("user_id")
	if userID == "" {
		c.JSON(http.StatusUnauthorized, gin.H{"error": "Unauthorized"})
		return
	}

	var req struct {
		Name        string                `json:"name" binding:"required"`
		Description string                `json:"description"`
		Lang        string                `json:"lang"`   // "zh" or "en", used when config is omitted
		Config      *store.StrategyConfig `json:"config"` // optional — uses default if omitted
	}

	if err := c.ShouldBindJSON(&req); err != nil {
		SafeBadRequest(c, "Invalid request parameters")
		return
	}

	// Use default config when none provided
	if req.Config == nil {
		lang := req.Lang
		if lang == "" {
			lang = "zh"
		}
		defaultCfg := store.GetDefaultStrategyConfig(lang)
		req.Config = &defaultCfg
	}

	// Serialize configuration
	if err := req.Config.Validate(); err != nil {
		SafeBadRequest(c, err.Error())
		return
	}
	configJSON, err := json.Marshal(req.Config)
	if err != nil {
		SafeInternalError(c, "Serialize configuration", err)
		return
	}

	strategy := &store.Strategy{
		ID:          uuid.New().String(),
		UserID:      userID,
		Name:        req.Name,
		Description: req.Description,
		IsActive:    false,
		IsDefault:   false,
		Config:      string(configJSON),
	}

	if err := s.store.Strategy().Create(strategy); err != nil {
		SafeInternalError(c, "Failed to create strategy", err)
		return
	}
	// Version history (2026-10-04): anchor version 1 so the iteration
	// timeline starts at creation, not at the first later save.
	if err := s.store.Strategy().RecordInitialVersion(strategy.ID, string(configJSON), "create", 0); err != nil {
		logger.Warnf("⚠️ Failed to record initial config version for %s: %v", strategy.ID, err)
	}

	// Validate configuration and collect warnings
	warnings := validateStrategyConfig(req.Config)

	response := gin.H{
		"id":      strategy.ID,
		"message": "Strategy created successfully",
	}
	if len(warnings) > 0 {
		response["warnings"] = warnings
	}

	c.JSON(http.StatusOK, response)
}

// handleUpdateStrategy Update strategy.
// The incoming config is merged with the existing one: top-level sections present in the
// request overwrite the corresponding existing sections; absent sections are preserved.
// This prevents partial updates from zeroing out unmentioned fields.
func (s *Server) handleUpdateStrategy(c *gin.Context) {
	s.traderOpsMu.Lock()
	defer s.traderOpsMu.Unlock()
	userID := c.GetString("user_id")
	strategyID := c.Param("id")

	if userID == "" {
		c.JSON(http.StatusUnauthorized, gin.H{"error": "Unauthorized"})
		return
	}

	// Check if it's a system default strategy
	existing, err := s.store.Strategy().Get(userID, strategyID)
	if err != nil {
		c.JSON(http.StatusNotFound, gin.H{"error": "Strategy not found"})
		return
	}
	if existing.IsDefault {
		c.JSON(http.StatusForbidden, gin.H{"error": "Cannot modify system default strategy"})
		return
	}

	var req struct {
		Name          string          `json:"name"`
		Description   string          `json:"description"`
		Config        json.RawMessage `json:"config"` // raw JSON so we can merge
		IsPublic      *bool           `json:"is_public"`
		ConfigVisible *bool           `json:"config_visible"`
		// BaseUpdatedAt is the updated_at the editor loaded its config copy
		// at. A mismatch means something else (another tab, a backend
		// script) changed the row after the page opened — the 09-14
		// sl_min_atr_mult rollback rode exactly this window, so the save is
		// refused with 409 instead of silently overwriting. Empty = legacy
		// client, no guard (round-4 review R4-5).
		BaseUpdatedAt string `json:"base_updated_at"`
	}

	if err := c.ShouldBindJSON(&req); err != nil {
		SafeBadRequest(c, "Invalid request parameters")
		return
	}

	// Optimistic-concurrency guard (round-4 review R4-5): refuse the save
	// when the row moved since the editor's snapshot. json.Marshal renders
	// time.Time as RFC3339Nano — the same format the GET endpoints ship.
	if req.BaseUpdatedAt != "" && !existing.UpdatedAt.IsZero() &&
		req.BaseUpdatedAt != existing.UpdatedAt.Format(time.RFC3339Nano) {
		logger.Warnf("⚠️ Strategy %s save refused (stale editor): base_updated_at %s ≠ current %s — a UI save would have rolled back newer changes",
			strategyID, req.BaseUpdatedAt, existing.UpdatedAt.Format(time.RFC3339Nano))
		c.JSON(http.StatusConflict, gin.H{
			"error":              "配置已被其他修改更新（另一标签页或后台脚本改动过该策略）。本次保存已拒绝，以防旧表单回滚最新配置——请刷新页面核对后重试。",
			"current_updated_at": existing.UpdatedAt.Format(time.RFC3339Nano),
		})
		return
	}

	// Start with the existing config as base — preserves all unmentioned fields.
	var mergedConfig store.StrategyConfig
	if err := json.Unmarshal([]byte(existing.Config), &mergedConfig); err != nil {
		// If existing config is corrupt, start from zero
		mergedConfig = store.StrategyConfig{}
	}

	// Apply incoming config on top: top-level sections present in the request overwrite
	// their corresponding existing section; absent sections remain unchanged.
	if len(req.Config) > 0 && string(req.Config) != "null" {
		if err := json.Unmarshal(req.Config, &mergedConfig); err != nil {
			SafeBadRequest(c, "Invalid config JSON")
			return
		}
	}

	// Token overflow check — block save if all models exceed context limits.
	if err := mergedConfig.Validate(); err != nil {
		SafeBadRequest(c, err.Error())
		return
	}
	// Runs BEFORE the DB write: the old order persisted + reloaded traders
	// first and only then returned 400, leaving the over-limit config live
	// (round-4 review R4-27d).
	if mergedConfig.StrategyType == "" || mergedConfig.StrategyType == "ai_trading" {
		estimate := mergedConfig.EstimateTokens()
		allExceed := true
		for _, ml := range estimate.ModelLimits {
			if ml.UsagePct <= 100 {
				allExceed = false
				break
			}
		}
		if allExceed && len(estimate.ModelLimits) > 0 {
			c.JSON(http.StatusBadRequest, gin.H{
				"error":          fmt.Sprintf("Estimated %d tokens exceeds all known model context limits. Reduce coins, timeframes, or K-line count.", estimate.Total),
				"token_estimate": estimate,
			})
			return
		}
	}

	// Preserve existing name/description when not supplied
	name := req.Name
	if name == "" {
		name = existing.Name
	}
	description := req.Description
	if description == "" {
		description = existing.Description
	}

	// Visibility flags are pointers: a client that omits them (non-UI
	// scripts PUTting only config) must not reset them to false
	// (round-4 review R4-27e).
	isPublic := existing.IsPublic
	if req.IsPublic != nil {
		isPublic = *req.IsPublic
	}
	configVisible := existing.ConfigVisible
	if req.ConfigVisible != nil {
		configVisible = *req.ConfigVisible
	}

	configJSON, err := json.Marshal(mergedConfig)
	if err != nil {
		SafeInternalError(c, "Serialize configuration", err)
		return
	}

	strategy := &store.Strategy{
		ID:            strategyID,
		UserID:        userID,
		Name:          name,
		Description:   description,
		Config:        string(configJSON),
		IsPublic:      isPublic,
		ConfigVisible: configVisible,
	}

	if err := s.store.Strategy().Update(strategy, existing.UpdatedAt); err != nil {
		if errors.Is(err, store.ErrStrategyConflict) {
			c.JSON(http.StatusConflict, gin.H{"error": "Strategy changed; refresh before saving"})
			return
		}
		SafeInternalError(c, "Failed to update strategy", err)
		return
	}

	// Version history (2026-10-04): every persisted save becomes an
	// append-only snapshot with a field-level diff against the previous
	// version. Hash-deduped, so a no-op save records nothing.
	if err := s.store.Strategy().RecordConfigChange(strategyID, existing.Config, existing.UpdatedAt.UnixMilli(), string(configJSON), "save"); err != nil {
		logger.Warnf("⚠️ Failed to record config version for %s: %v", strategyID, err)
	}

	// Validate merged configuration and collect warnings
	warnings := validateStrategyConfig(&mergedConfig)

	// Reload traders that use this strategy so config changes (coin-source
	// limits, indicators, risk control) take effect without a restart —
	// same behavior as model/exchange config updates.
	//
	// 2026-10-01 (user report "保存时间太久 没成功"): the reload used to run
	// INLINE in this request — removeTraderForReload's Stop() joins the
	// in-flight AI decision cycle (GLM calls routinely run 1-10min), so
	// saving a strategy while a trader was mid-cycle hung the request for
	// minutes, and the web client's 15s timeout then reported "保存超时"
	// for a save that actually succeeded. Persist → respond; the stop→
	// reload chain runs in the background (the manager's loadMu serializes
	// reloads and keeps old-stopped-before-new-started ordering).
	traders, _ := s.store.Trader().List(userID)
	reloadTargets := make([]string, 0, len(traders))
	for _, t := range traders {
		if t.StrategyID == strategyID {
			reloadTargets = append(reloadTargets, t.ID)
		}
	}
	if len(reloadTargets) > 0 {
		targets := reloadTargets
		go func() {
			for _, tID := range targets {
				logger.Infof("🔄 Strategy %s changed — reloading trader %s to apply new config (background)", strategyID, tID)
				s.removeTraderForReload(userID, tID)
			}
			if err := s.traderManager.LoadUserTradersFromStore(s.store, userID); err != nil {
				logger.Warnf("⚠️ Failed to reload traders after strategy update: %v", err)
			}
		}()
	}

	response := gin.H{"message": "Strategy updated successfully", "reload": "background", "updated_at": strategy.UpdatedAt, "config": mergedConfig}
	if len(reloadTargets) > 0 {
		response["reloaded_traders"] = len(reloadTargets)
	}
	if len(warnings) > 0 {
		response["warnings"] = warnings
	}

	c.JSON(http.StatusOK, response)
}

// handleDeleteStrategy Delete strategy
func (s *Server) handleDeleteStrategy(c *gin.Context) {
	userID := c.GetString("user_id")
	strategyID := c.Param("id")

	if userID == "" {
		c.JSON(http.StatusUnauthorized, gin.H{"error": "Unauthorized"})
		return
	}

	if err := s.store.Strategy().Delete(userID, strategyID); err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": SanitizeError(err, "Failed to delete strategy")})
		return
	}

	c.JSON(http.StatusOK, gin.H{"message": "Strategy deleted successfully"})
}

// handleActivateStrategy Activate strategy
func (s *Server) handleActivateStrategy(c *gin.Context) {
	userID := c.GetString("user_id")
	strategyID := c.Param("id")

	if userID == "" {
		c.JSON(http.StatusUnauthorized, gin.H{"error": "Unauthorized"})
		return
	}

	if err := s.store.Strategy().SetActive(userID, strategyID); err != nil {
		SafeInternalError(c, "Failed to activate strategy", err)
		return
	}

	c.JSON(http.StatusOK, gin.H{"message": "Strategy activated successfully"})
}

// handleDuplicateStrategy Duplicate strategy
func (s *Server) handleDuplicateStrategy(c *gin.Context) {
	userID := c.GetString("user_id")
	sourceID := c.Param("id")

	if userID == "" {
		c.JSON(http.StatusUnauthorized, gin.H{"error": "Unauthorized"})
		return
	}

	var req struct {
		Name string `json:"name" binding:"required"`
	}

	if err := c.ShouldBindJSON(&req); err != nil {
		SafeBadRequest(c, "Invalid request parameters")
		return
	}

	newID := uuid.New().String()
	if err := s.store.Strategy().Duplicate(userID, sourceID, newID, req.Name); err != nil {
		SafeInternalError(c, "Failed to duplicate strategy", err)
		return
	}
	// Version history: the duplicate's timeline starts from its copied config.
	if source, err := s.store.Strategy().Get(userID, sourceID); err == nil {
		if err := s.store.Strategy().RecordInitialVersion(newID, source.Config, "duplicate", 0); err != nil {
			logger.Warnf("⚠️ Failed to record initial version for duplicate %s: %v", newID, err)
		}
	}

	c.JSON(http.StatusOK, gin.H{
		"id":      newID,
		"message": "Strategy duplicated successfully",
	})
}

// handleGetActiveStrategy Get currently active strategy
func (s *Server) handleGetActiveStrategy(c *gin.Context) {
	userID := c.GetString("user_id")

	if userID == "" {
		c.JSON(http.StatusUnauthorized, gin.H{"error": "Unauthorized"})
		return
	}

	strategy, err := s.store.Strategy().GetActive(userID)
	if err != nil {
		c.JSON(http.StatusNotFound, gin.H{"error": "No active strategy"})
		return
	}

	var config store.StrategyConfig
	json.Unmarshal([]byte(strategy.Config), &config)

	c.JSON(http.StatusOK, gin.H{
		"id":          strategy.ID,
		"name":        strategy.Name,
		"description": strategy.Description,
		"is_active":   strategy.IsActive,
		"is_default":  strategy.IsDefault,
		"config":      config,
		"created_at":  strategy.CreatedAt,
		"updated_at":  strategy.UpdatedAt,
	})
}

// handleGetDefaultStrategyConfig Get default strategy configuration template
func (s *Server) handleGetDefaultStrategyConfig(c *gin.Context) {
	// Get language from query parameter, default to "en"
	lang := c.Query("lang")
	if lang != "zh" {
		lang = "en"
	}

	// Return default configuration with i18n support
	defaultConfig := store.GetDefaultStrategyConfig(lang)
	c.JSON(http.StatusOK, defaultConfig)
}

// handlePreviewPrompt Preview prompt generated by strategy
func (s *Server) handlePreviewPrompt(c *gin.Context) {
	userID := c.GetString("user_id")
	if userID == "" {
		c.JSON(http.StatusUnauthorized, gin.H{"error": "Unauthorized"})
		return
	}

	var req struct {
		Config        store.StrategyConfig `json:"config" binding:"required"`
		AccountEquity float64              `json:"account_equity"`
		PromptVariant string               `json:"prompt_variant"`
	}

	if err := c.ShouldBindJSON(&req); err != nil {
		SafeBadRequest(c, "Invalid request parameters")
		return
	}

	// Use default values
	if req.AccountEquity <= 0 {
		req.AccountEquity = 1000.0 // Default simulated account equity
	}
	if req.PromptVariant == "" {
		req.PromptVariant = "balanced"
	}

	// Create strategy engine to build prompt
	engine := kernel.NewStrategyEngine(&req.Config)

	// Build system prompt (using built-in method from strategy engine)
	systemPrompt := engine.BuildSystemPrompt(
		req.AccountEquity,
		req.PromptVariant,
	)

	c.JSON(http.StatusOK, gin.H{
		"system_prompt":  systemPrompt,
		"prompt_variant": req.PromptVariant,
		"config_summary": gin.H{
			"coin_source":      req.Config.CoinSource.SourceType,
			"primary_tf":       req.Config.Indicators.Klines.PrimaryTimeframe,
			"btc_eth_leverage": req.Config.RiskControl.BTCETHMaxLeverage,
			"altcoin_leverage": req.Config.RiskControl.AltcoinMaxLeverage,
			"max_positions":    req.Config.RiskControl.MaxPositions,
		},
	})
}

// handleStrategyTestRun AI test run (does not execute trades, only returns AI analysis results)
func (s *Server) handleStrategyTestRun(c *gin.Context) {
	userID := c.GetString("user_id")
	if userID == "" {
		c.JSON(http.StatusUnauthorized, gin.H{"error": "Unauthorized"})
		return
	}

	var req struct {
		Config        store.StrategyConfig `json:"config" binding:"required"`
		PromptVariant string               `json:"prompt_variant"`
		AIModelID     string               `json:"ai_model_id"`
		RunRealAI     bool                 `json:"run_real_ai"`
	}

	if err := c.ShouldBindJSON(&req); err != nil {
		SafeBadRequest(c, "Invalid request parameters")
		return
	}

	if req.PromptVariant == "" {
		req.PromptVariant = "balanced"
	}

	// Create strategy engine to build prompt
	engine := kernel.NewStrategyEngine(&req.Config)

	// Get candidate coins
	candidates, err := engine.GetCandidateCoins()
	if err != nil {
		logger.Errorf("[API Error] Failed to get candidate coins: %v", err)
		c.JSON(http.StatusInternalServerError, gin.H{
			"error":       "Failed to get candidate coins",
			"ai_response": "",
		})
		return
	}

	// Get timeframe configuration
	timeframes := req.Config.Indicators.Klines.SelectedTimeframes
	primaryTimeframe := req.Config.Indicators.Klines.PrimaryTimeframe
	klineCount := req.Config.Indicators.Klines.PrimaryCount

	// If no timeframes selected, use default values
	if len(timeframes) == 0 {
		// Backward compatibility: use primary and longer timeframes
		if primaryTimeframe != "" {
			timeframes = append(timeframes, primaryTimeframe)
		} else {
			timeframes = append(timeframes, "3m")
		}
		if req.Config.Indicators.Klines.LongerTimeframe != "" {
			timeframes = append(timeframes, req.Config.Indicators.Klines.LongerTimeframe)
		}
	}
	if primaryTimeframe == "" {
		primaryTimeframe = timeframes[0]
	}
	if klineCount <= 0 {
		klineCount = 30
	}

	fmt.Printf("📊 Using timeframes: %v, primary: %s, kline count: %d\n", timeframes, primaryTimeframe, klineCount)

	// Get real market data (using multiple timeframes)
	marketDataMap := make(map[string]*market.Data)
	for _, coin := range candidates {
		data, err := market.GetWithTimeframes(coin.Symbol, timeframes, primaryTimeframe, klineCount)
		if err != nil {
			// If getting data for a coin fails, log but continue
			fmt.Printf("⚠️  Failed to get market data for %s: %v\n", coin.Symbol, err)
			continue
		}
		marketDataMap[coin.Symbol] = data
	}

	// Fetch quantitative data for each candidate coin
	symbols := make([]string, 0, len(candidates))
	for _, c := range candidates {
		symbols = append(symbols, c.Symbol)
	}
	quantDataMap := engine.FetchQuantDataBatch(symbols)

	// Fetch OI ranking data (market-wide position changes)
	oiRankingData := engine.FetchOIRankingData()

	// Fetch NetFlow ranking data (market-wide fund flow)
	netFlowRankingData := engine.FetchNetFlowRankingData()

	// Fetch Price ranking data (market-wide gainers/losers)
	priceRankingData := engine.FetchPriceRankingData()

	// Build real context (for generating User Prompt)
	testContext := &kernel.Context{
		CurrentTime:    time.Now().UTC().Format("2006-01-02 15:04:05 UTC"),
		RuntimeMinutes: 0,
		CallCount:      1,
		Account: kernel.AccountInfo{
			TotalEquity:      1000.0,
			AvailableBalance: 1000.0,
			UnrealizedPnL:    0,
			TotalPnL:         0,
			TotalPnLPct:      0,
			MarginUsed:       0,
			MarginUsedPct:    0,
			PositionCount:    0,
		},
		Positions:          []kernel.PositionInfo{},
		CandidateCoins:     candidates,
		PromptVariant:      req.PromptVariant,
		MarketDataMap:      marketDataMap,
		QuantDataMap:       quantDataMap,
		OIRankingData:      oiRankingData,
		NetFlowRankingData: netFlowRankingData,
		PriceRankingData:   priceRankingData,
	}

	// Build System Prompt
	systemPrompt := engine.BuildSystemPrompt(1000.0, req.PromptVariant)

	// Build User Prompt (using real market data)
	userPrompt := engine.BuildUserPrompt(testContext)

	// If requesting real AI call
	if req.RunRealAI && req.AIModelID != "" {
		aiResponse, aiErr := s.runRealAITest(userID, req.AIModelID, systemPrompt, userPrompt)
		if aiErr != nil {
			c.JSON(http.StatusOK, gin.H{
				"system_prompt":   systemPrompt,
				"user_prompt":     userPrompt,
				"candidate_count": len(candidates),
				"candidates":      candidates,
				"prompt_variant":  req.PromptVariant,
				"ai_response":     fmt.Sprintf("❌ AI call failed: %s", aiErr.Error()),
				"ai_error":        aiErr.Error(),
				"note":            "AI call error",
			})
			return
		}

		c.JSON(http.StatusOK, gin.H{
			"system_prompt":   systemPrompt,
			"user_prompt":     userPrompt,
			"candidate_count": len(candidates),
			"candidates":      candidates,
			"prompt_variant":  req.PromptVariant,
			"ai_response":     aiResponse,
			"note":            "✅ Real AI test run successful",
		})
		return
	}

	// Return result (without actually calling AI, only return built prompt)
	c.JSON(http.StatusOK, gin.H{
		"system_prompt":   systemPrompt,
		"user_prompt":     userPrompt,
		"candidate_count": len(candidates),
		"candidates":      candidates,
		"prompt_variant":  req.PromptVariant,
		"ai_response":     "Please select an AI model and click 'Run Test' to perform real AI analysis.",
		"note":            "AI model not selected or real AI call not enabled",
	})
}

// runRealAITest Execute real AI test call
func (s *Server) runRealAITest(userID, modelID, systemPrompt, userPrompt string) (string, error) {
	// Get AI model configuration
	model, err := s.store.AIModel().Get(userID, modelID)
	if err != nil {
		return "", fmt.Errorf("failed to get AI model: %w", err)
	}

	if !model.Enabled {
		return "", fmt.Errorf("AI model %s is not enabled", model.Name)
	}

	if model.APIKey == "" {
		return "", fmt.Errorf("AI model %s is missing API Key", model.Name)
	}

	// Create AI client via registry
	provider := model.Provider
	apiKey := string(model.APIKey)

	aiClient := mcp.NewAIClientByProvider(provider)
	if aiClient == nil {
		aiClient = mcp.NewClient()
	}

	aiClient.SetAPIKey(apiKey, model.CustomAPIURL, model.CustomModelName)

	// Call AI API
	response, err := aiClient.CallWithMessages(systemPrompt, userPrompt)
	if err != nil {
		return "", fmt.Errorf("AI API call failed: %w", err)
	}

	return response, nil
}

// handleEntryQualityStats serves the quality→outcome backtest aggregation:
// decisions bucketed by the model's self-assessed entry quality, joined with
// realized trade outcomes from the journal.
func (s *Server) handleEntryQualityStats(c *gin.Context) {
	userID := c.GetString("user_id")
	if userID == "" {
		c.JSON(http.StatusUnauthorized, gin.H{"error": "Unauthorized"})
		return
	}
	traderID := c.Query("trader_id")
	if traderID == "" {
		SafeBadRequest(c, "trader_id is required")
		return
	}
	// Ownership: the trader must belong to the caller.
	traders, err := s.store.Trader().ListAll()
	if err != nil {
		c.JSON(http.StatusInternalServerError, gin.H{"error": "failed to list traders"})
		return
	}
	owned := false
	for _, t := range traders {
		if t.ID == traderID && t.UserID == userID {
			owned = true
			break
		}
	}
	if !owned {
		c.JSON(http.StatusForbidden, gin.H{"error": "Trader not found for this user"})
		return
	}
	stats, err := s.store.EntryAssessment().BucketStats(traderID)
	if err != nil {
		c.JSON(http.StatusInternalServerError, gin.H{"error": "failed to aggregate"})
		return
	}
	c.JSON(http.StatusOK, gin.H{"trader_id": traderID, "buckets": stats})
}

// handleGetStrategyVersions serves the config iteration timeline for one
// strategy: every persisted config snapshot (append-only) with its field-
// level diff against the previous version, joined with the realized trade
// performance of trades ENTERED during that version's active window.
//
// Lazy self-heal on read: a strategy with no recorded history gets a
// baseline anchor from its current config, and a current config whose hash
// differs from the newest row (a direct DB write no other path captured)
// is recorded as an "external" change before listing. Trades are attributed
// across ALL of the user's traders bound to this strategy; the stats window
// is each version's [changed_at, next.changed_at).
func (s *Server) handleGetStrategyVersions(c *gin.Context) {
	userID := c.GetString("user_id")
	strategyID := c.Param("id")
	if userID == "" {
		c.JSON(http.StatusUnauthorized, gin.H{"error": "Unauthorized"})
		return
	}

	strategy, err := s.store.Strategy().Get(userID, strategyID)
	if err != nil {
		c.JSON(http.StatusNotFound, gin.H{"error": "Strategy not found"})
		return
	}

	// Self-heal: anchor + backfill missing versions (lazy, once per change).
	if err := s.store.Strategy().EnsureConfigVersionBaseline(strategyID, strategy.Config, "baseline", strategy.UpdatedAt.UnixMilli()); err != nil {
		logger.Warnf("⚠️ versions: baseline anchor failed for %s: %v", strategyID, err)
	}
	currentHash := store.HashConfigJSON(strategy.Config)
	if latest, err := s.store.Strategy().LatestConfigVersion(strategyID); err == nil && latest.ConfigHash != currentHash {
		if err := s.store.Strategy().RecordConfigChange(strategyID, latest.Config, latest.ChangedAt, strategy.Config, "external"); err != nil {
			logger.Warnf("⚠️ versions: external-change backfill failed for %s: %v", strategyID, err)
		}
	}

	versions, err := s.store.Strategy().ListConfigVersions(strategyID)
	if err != nil {
		SafeInternalError(c, "Failed to list config versions", err)
		return
	}

	// All of this user's traders running this strategy — trades from any of
	// them count toward the version's realized performance.
	traders, _ := s.store.Trader().List(userID)
	traderIDs := make([]string, 0, len(traders))
	for _, t := range traders {
		if t.StrategyID == strategyID {
			traderIDs = append(traderIDs, t.ID)
		}
	}

	out := make([]gin.H, 0, len(versions))
	for i, v := range versions {
		var windowEnd int64
		if i+1 < len(versions) {
			windowEnd = versions[i+1].ChangedAt
		}
		stats, err := s.store.TradeJournal().StatsForWindow(traderIDs, v.ChangedAt, windowEnd)
		if err != nil {
			logger.Warnf("⚠️ versions: stats for %s@%d failed: %v", strategyID, v.ChangedAt, err)
			stats = &store.VersionStats{}
		}
		var summary []store.ConfigDiffEntry
		_ = json.Unmarshal([]byte(v.Summary), &summary)

		var cfg store.StrategyConfig
		_ = json.Unmarshal([]byte(v.Config), &cfg)

		out = append(out, gin.H{
			"id":           v.ID,
			"config_hash":  v.ConfigHash,
			"risk_hash":    v.RiskHash,
			"source":       v.Source,
			"changed_at":   v.ChangedAt,
			"summary":      summary,
			"stats":        stats,
			"risk_control": cfg.RiskControl,
			"coin_source":  cfg.CoinSource,
		})
	}

	c.JSON(http.StatusOK, gin.H{
		"strategy_id":   strategyID,
		"trader_ids":    traderIDs,
		"current_hash":  currentHash,
		"updated_at":    strategy.UpdatedAt,
		"versions":      out,
		"version_count": len(out),
	})
}
