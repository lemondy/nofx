package api

import (
	"encoding/json"
	"fmt"
	"net/http"
	"sort"
	"strings"

	"nofx/config"
	"nofx/crypto"
	"nofx/logger"
	"nofx/security"
	nofxstore "nofx/store"

	"github.com/gin-gonic/gin"
)

type ModelConfig struct {
	ID           string `json:"id"`
	Name         string `json:"name"`
	Provider     string `json:"provider"`
	Enabled      bool   `json:"enabled"`
	APIKey       string `json:"apiKey,omitempty"`
	CustomAPIURL string `json:"customApiUrl,omitempty"`
}

// SafeModelConfig Safe model configuration structure (does not contain sensitive information)
type SafeModelConfig struct {
	ID              string `json:"id"`
	Name            string `json:"name"`
	Provider        string `json:"provider"`
	Enabled         bool   `json:"enabled"`
	CustomAPIURL    string `json:"customApiUrl"`    // Custom API URL (usually not sensitive)
	CustomModelName string `json:"customModelName"` // Custom model name (not sensitive)
	WalletAddress   string `json:"walletAddress,omitempty"`
	BalanceUSDC     string `json:"balanceUsdc,omitempty"`
}

type UpdateModelConfigRequest struct {
	Models map[string]struct {
		Enabled         bool   `json:"enabled"`
		ClearAPIKey     bool   `json:"clear_api_key"`
		APIKey          string `json:"api_key"`
		CustomAPIURL    string `json:"custom_api_url"`
		CustomModelName string `json:"custom_model_name"`
	} `json:"models"`
}

// handleGetModelConfigs Get AI model configurations
func (s *Server) handleGetModelConfigs(c *gin.Context) {
	userID := c.GetString("user_id")
	logger.Infof("🔍 Querying AI model configs for user %s", userID)
	models, err := s.store.AIModel().List(userID)
	if err != nil {
		logger.Infof("❌ Failed to get AI model configs: %v", err)
		SafeInternalError(c, "Failed to get AI model configs", err)
		return
	}

	// If no models in database, return default models
	if len(models) == 0 {
		logger.Infof("⚠️ No AI models in database, returning defaults")
		defaultModels := []SafeModelConfig{
			{ID: "deepseek", Name: "DeepSeek AI", Provider: "deepseek", Enabled: false},
			{ID: "qwen", Name: "Qwen AI", Provider: "qwen", Enabled: false},
			{ID: "openai", Name: "OpenAI", Provider: "openai", Enabled: false},
			{ID: "claude", Name: "Claude AI", Provider: "claude", Enabled: false},
			{ID: "gemini", Name: "Gemini AI", Provider: "gemini", Enabled: false},
			{ID: "grok", Name: "Grok AI", Provider: "grok", Enabled: false},
			{ID: "kimi", Name: "Kimi AI", Provider: "kimi", Enabled: false},
			{ID: "minimax", Name: "MiniMax AI", Provider: "minimax", Enabled: false},
			{ID: "glm", Name: "GLM AI", Provider: "glm", Enabled: false},
			{ID: "custom", Name: "Custom API", Provider: "custom", Enabled: false},
		}
		c.JSON(http.StatusOK, defaultModels)
		return
	}

	logger.Infof("✅ Found %d AI model configs", len(models))

	// Convert to safe response structure, remove sensitive information
	safeModels := make([]SafeModelConfig, len(models))
	for i, model := range models {
		safeModel := SafeModelConfig{
			ID:              model.ID,
			Name:            model.Name,
			Provider:        model.Provider,
			Enabled:         model.Enabled,
			CustomAPIURL:    model.CustomAPIURL,
			CustomModelName: model.CustomModelName,
		}

		safeModels[i] = safeModel
	}

	c.JSON(http.StatusOK, safeModels)
}

// handleUpdateModelConfigs Update AI model configurations (supports both encrypted and plain text based on config)
func (s *Server) handleUpdateModelConfigs(c *gin.Context) {
	s.traderOpsMu.Lock()
	defer s.traderOpsMu.Unlock()
	userID := c.GetString("user_id")
	cfg := config.Get()

	// Read raw request body
	bodyBytes, err := c.GetRawData()
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": "Failed to read request body"})
		return
	}

	var req UpdateModelConfigRequest

	// Check if transport encryption is enabled
	if !cfg.TransportEncryption {
		// Transport encryption disabled, accept plain JSON
		if err := json.Unmarshal(bodyBytes, &req); err != nil {
			logger.Infof("❌ Failed to parse plain JSON request: %v", err)
			c.JSON(http.StatusBadRequest, gin.H{"error": "Invalid request format"})
			return
		}
		logger.Infof("📝 Received plain text model config (UserID: %s)", userID)
	} else {
		// Transport encryption enabled, require encrypted payload
		var encryptedPayload crypto.EncryptedPayload
		if err := json.Unmarshal(bodyBytes, &encryptedPayload); err != nil {
			logger.Infof("❌ Failed to parse encrypted payload: %v", err)
			c.JSON(http.StatusBadRequest, gin.H{"error": "Invalid request format, encrypted transmission required"})
			return
		}

		// Verify encrypted data
		if encryptedPayload.WrappedKey == "" {
			logger.Infof("❌ Detected unencrypted request (UserID: %s)", userID)
			c.JSON(http.StatusBadRequest, gin.H{
				"error":   "This endpoint only supports encrypted transmission, please use encrypted client",
				"code":    "ENCRYPTION_REQUIRED",
				"message": "Encrypted transmission is required for security reasons",
			})
			return
		}

		// Decrypt data
		decrypted, err := s.cryptoHandler.cryptoService.DecryptSensitiveDataForUser(&encryptedPayload, userID)
		if err != nil {
			logger.Infof("❌ Failed to decrypt model config (UserID: %s): %v", userID, err)
			c.JSON(http.StatusBadRequest, gin.H{"error": "Failed to decrypt data"})
			return
		}

		// Parse decrypted data
		if err := json.Unmarshal([]byte(decrypted), &req); err != nil {
			logger.Infof("❌ Failed to parse decrypted data: %v", err)
			c.JSON(http.StatusBadRequest, gin.H{"error": "Failed to parse decrypted data"})
			return
		}
		logger.Infof("🔓 Decrypted model config data (UserID: %s)", userID)
	}

	// Sort model IDs deterministically so user-prefixed DB records (<userID>_custom)
	// run before unprefixed alias keys ("custom") if a client submits both.
	modelIDs := make([]string, 0, len(req.Models))
	for modelID := range req.Models {
		modelIDs = append(modelIDs, modelID)
	}
	userPrefix := userID + "_"
	sort.Slice(modelIDs, func(i, j int) bool {
		pi := strings.HasPrefix(modelIDs[i], userPrefix)
		pj := strings.HasPrefix(modelIDs[j], userPrefix)
		if pi != pj {
			return pi
		}
		return modelIDs[i] < modelIDs[j]
	})

	// Snapshot current models once so unchanged entries in a full-list PUT
	// don't needlessly stop and reload running traders.
	existingModels, _ := s.store.AIModel().List(userID)
	findExistingModel := func(modelID string) *nofxstore.AIModel {
		for _, m := range existingModels {
			if m.ID == modelID {
				return m
			}
		}
		for _, m := range existingModels {
			if m.Provider == modelID {
				return m
			}
		}
		return nil
	}

	// Update each model's configuration and track traders that need reload
	tradersToReload := make(map[string]bool)
	for _, modelID := range modelIDs {
		modelData := req.Models[modelID]
		// SSRF protection: validate custom_api_url before storing
		if modelData.CustomAPIURL != "" {
			cleanURL := strings.TrimSuffix(modelData.CustomAPIURL, "#")
			if err := security.ValidateURL(cleanURL); err != nil {
				c.JSON(http.StatusBadRequest, gin.H{"error": fmt.Sprintf("Invalid custom_api_url for model %s: %s", modelID, err.Error())})
				return
			}
		}

		before := findExistingModel(modelID)
		changed := before == nil ||
			before.Enabled != modelData.Enabled ||
			before.CustomAPIURL != modelData.CustomAPIURL ||
			before.CustomModelName != modelData.CustomModelName ||
			(modelData.ClearAPIKey && string(before.APIKey) != "") ||
			(modelData.APIKey != "" && string(before.APIKey) != modelData.APIKey)

		if changed {
			// Find traders using this AI model BEFORE updating
			traders, _ := s.store.Trader().ListByAIModelID(userID, modelID)
			for _, t := range traders {
				tradersToReload[t.ID] = true
			}
			if before != nil && before.ID != modelID {
				moreTraders, _ := s.store.Trader().ListByAIModelID(userID, before.ID)
				for _, t := range moreTraders {
					tradersToReload[t.ID] = true
				}
			}
		}

		if !changed {
			continue
		}

		err := s.store.AIModel().Update(userID, modelID, modelData.Enabled, modelData.APIKey, modelData.CustomAPIURL, modelData.CustomModelName, modelData.ClearAPIKey)
		if err != nil {
			SafeInternalError(c, fmt.Sprintf("Update model %s", modelID), err)
			return
		}
		if before != nil {
			before.Enabled = modelData.Enabled
			before.CustomAPIURL = modelData.CustomAPIURL
			before.CustomModelName = modelData.CustomModelName
			if modelData.ClearAPIKey {
				before.APIKey = ""
			} else if modelData.APIKey != "" {
				before.APIKey = nofxstore.AIModel{}.APIKey
				before.APIKey = crypto.EncryptedString(modelData.APIKey)
			}
		}
	}

	// Remove affected traders from memory BEFORE reloading to pick up new config.
	// 2026-10-01: the stop→reload chain runs in the background — its Stop()
	// joins the in-flight AI decision cycle (1-10min on slow models) and used
	// to hang this save request for minutes. Config is already persisted; the
	// manager's loadMu serializes reloads and keeps the stop-before-reload
	// ordering.
	reloadTargets := make([]string, 0, len(tradersToReload))
	for traderID := range tradersToReload {
		reloadTargets = append(reloadTargets, traderID)
	}
	if len(reloadTargets) > 0 {
		targets := reloadTargets
		go func() {
			for _, traderID := range targets {
				logger.Infof("🔄 Removing trader %s from memory to reload with new AI model config (background)", traderID)
				s.removeTraderForReload(userID, traderID)
				if err := s.traderManager.LoadUserTradersFromStore(s.store, userID); err != nil {
					logger.Infof("⚠️ Failed to reload user traders into memory: %v", err)
					// Don't return error here since model config was successfully updated to database
				}
			}
		}()
	}

	logger.Infof("✓ AI model config updated: %d model(s)", len(req.Models))
	c.JSON(http.StatusOK, gin.H{"message": "Model configuration updated", "reload": "background"})
}

// handleGetSupportedModels Get list of AI models supported by the system
func (s *Server) handleGetSupportedModels(c *gin.Context) {
	// Return static list of supported AI models with default versions
	supportedModels := []map[string]interface{}{
		{"id": "deepseek", "name": "DeepSeek", "provider": "deepseek", "defaultModel": "deepseek-chat"},
		{"id": "qwen", "name": "Qwen", "provider": "qwen", "defaultModel": "qwen3-max"},
		{"id": "openai", "name": "OpenAI", "provider": "openai", "defaultModel": "gpt-5.1"},
		{"id": "claude", "name": "Claude", "provider": "claude", "defaultModel": "claude-opus-4-6"},
		{"id": "gemini", "name": "Google Gemini", "provider": "gemini", "defaultModel": "gemini-3-pro-preview"},
		{"id": "grok", "name": "Grok (xAI)", "provider": "grok", "defaultModel": "grok-3-latest"},
		{"id": "kimi", "name": "Kimi (Moonshot)", "provider": "kimi", "defaultModel": "moonshot-v1-auto"},
		{"id": "minimax", "name": "MiniMax", "provider": "minimax", "defaultModel": "MiniMax-M2.7"},
		{"id": "glm", "name": "GLM (Zhipu)", "provider": "glm", "defaultModel": "glm-5"},
		{"id": "custom", "name": "Custom (OpenAI-compatible)", "provider": "custom", "defaultModel": ""},
	}

	c.JSON(http.StatusOK, supportedModels)
}
