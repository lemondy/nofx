package api

import (
	"bytes"
	"encoding/json"
	"io"
	"math"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/gin-gonic/gin"

	"nofx/logger"
	"nofx/store"
)

const factorMiningMaxFileSize = 8 << 20 // 8 MiB per file, including runs.jsonl.

const (
	factorMiningMaxZooFileSize = 128 << 20
	factorMiningZooGroupLimit  = 150
)

type factorMiningZooCacheEntry struct {
	mtime time.Time
	size  int64
	data  json.RawMessage
}

var factorMiningZooCache = struct {
	sync.Mutex
	entries map[string]factorMiningZooCacheEntry
}{entries: make(map[string]factorMiningZooCacheEntry)}

func factorMiningDir() string {
	if dir := os.Getenv("FACTOR_MINING_DIR"); dir != "" {
		return dir
	}
	return "data/factor_mining"
}

// readFactorMiningFile only receives server-defined paths, never request input.
// Limit the read as well as checking stat, since the writer may append meanwhile.
func readFactorMiningFile(path string) []byte {
	f, err := os.Open(path)
	if err != nil {
		if !os.IsNotExist(err) {
			logger.Warnf("[factor-mining] Cannot open %s: %v", path, err)
		}
		return nil
	}
	defer f.Close()
	info, err := f.Stat()
	if err != nil {
		logger.Warnf("[factor-mining] Cannot stat %s: %v", path, err)
		return nil
	}
	if info.Size() > factorMiningMaxFileSize {
		logger.Warnf("[factor-mining] Ignoring %s: exceeds 8 MiB", path)
		return nil
	}
	data, err := io.ReadAll(io.LimitReader(f, factorMiningMaxFileSize+1))
	if err != nil {
		logger.Warnf("[factor-mining] Cannot read %s: %v", path, err)
		return nil
	}
	if len(data) > factorMiningMaxFileSize {
		logger.Warnf("[factor-mining] Ignoring %s: exceeds 8 MiB", path)
		return nil
	}
	return data
}

func readFactorMiningJSON(path string) json.RawMessage {
	data := readFactorMiningFile(path)
	if data == nil {
		return nil
	}
	if !json.Valid(data) {
		logger.Warnf("[factor-mining] Invalid JSON in %s", path)
		return nil
	}
	return json.RawMessage(data)
}

// readFactorMiningZoo caches the trimmed response, never writing to the source.
// Hold the lock through parsing so concurrent requests only parse a new file once.
func readFactorMiningZoo(path string) json.RawMessage {
	path, err := filepath.Abs(path)
	if err != nil {
		logger.Warnf("[factor-mining] Cannot resolve zoo path: %v", err)
		return nil
	}
	factorMiningZooCache.Lock()
	defer factorMiningZooCache.Unlock()

	f, err := os.Open(path)
	if err != nil {
		delete(factorMiningZooCache.entries, path)
		if !os.IsNotExist(err) {
			logger.Warnf("[factor-mining] Cannot open %s: %v", path, err)
		}
		return nil
	}
	defer f.Close()
	info, err := f.Stat()
	if err != nil {
		delete(factorMiningZooCache.entries, path)
		logger.Warnf("[factor-mining] Cannot stat %s: %v", path, err)
		return nil
	}
	if cached, ok := factorMiningZooCache.entries[path]; ok && cached.mtime.Equal(info.ModTime()) && cached.size == info.Size() {
		return cached.data
	}
	delete(factorMiningZooCache.entries, path)
	if info.Size() > factorMiningMaxZooFileSize {
		logger.Warnf("[factor-mining] Ignoring %s: exceeds 128 MiB", path)
		return nil
	}
	data, err := io.ReadAll(io.LimitReader(f, factorMiningMaxZooFileSize+1))
	if err != nil {
		logger.Warnf("[factor-mining] Cannot read %s: %v", path, err)
		return nil
	}
	if len(data) > factorMiningMaxZooFileSize {
		logger.Warnf("[factor-mining] Ignoring %s: exceeds 128 MiB", path)
		return nil
	}
	trimmed, err := trimFactorMiningZoo(data)
	if err != nil {
		logger.Warnf("[factor-mining] Invalid JSON in %s: %v", path, err)
		return nil
	}
	factorMiningZooCache.entries[path] = factorMiningZooCacheEntry{info.ModTime(), info.Size(), trimmed}
	return trimmed
}

func trimFactorMiningZoo(data []byte) (json.RawMessage, error) {
	// RawMessage preserves unknown fields and numeric precision in the response.
	var zoo map[string]json.RawMessage
	if err := json.Unmarshal(data, &zoo); err != nil {
		return nil, err
	}
	if zoo == nil {
		return nil, nil
	}
	var factors []json.RawMessage
	if raw := zoo["factors"]; raw != nil {
		if err := json.Unmarshal(raw, &factors); err != nil {
			return nil, err
		}
	}
	type metrics struct {
		T *float64 `json:"t"`
	}
	type group struct {
		horizon int
		status  string
	}
	type rankedFactor struct {
		index int
		id    string
		t     float64
	}
	groups := make(map[group][]rankedFactor)
	full := make([]bool, len(factors))
	keep := make([]bool, len(factors))
	for i, raw := range factors {
		var factor struct {
			ID      string                     `json:"id"`
			Horizon int                        `json:"horizon"`
			Status  string                     `json:"status"`
			Train   *metrics                   `json:"train"`
			Val     *metrics                   `json:"val"`
			Forward map[string]json.RawMessage `json:"forward"`
		}
		if err := json.Unmarshal(raw, &factor); err != nil {
			return nil, err
		}
		if factor.Status == "accepted" || len(factor.Forward) > 0 {
			full[i], keep[i] = true, true
			continue
		}
		t := math.Inf(-1)
		if factor.Val != nil && factor.Val.T != nil {
			t = *factor.Val.T
		} else if factor.Train != nil && factor.Train.T != nil {
			t = *factor.Train.T
		}
		key := group{factor.Horizon, factor.Status}
		groups[key] = append(groups[key], rankedFactor{i, factor.ID, t})
	}
	for _, entries := range groups {
		sort.SliceStable(entries, func(i, j int) bool {
			if entries[i].t != entries[j].t {
				return entries[i].t > entries[j].t
			}
			return entries[i].id < entries[j].id
		})
		for _, entry := range entries[:min(len(entries), factorMiningZooGroupLimit)] {
			keep[entry.index] = true
		}
	}
	// Emit in original order, independent of map iteration order above.
	returned := make([]json.RawMessage, 0)
	for i, raw := range factors {
		if !keep[i] {
			continue
		}
		if !full[i] {
			var factor map[string]json.RawMessage
			if err := json.Unmarshal(raw, &factor); err != nil {
				return nil, err
			}
			delete(factor, "ic_monthly")
			var err error
			raw, err = json.Marshal(factor)
			if err != nil {
				return nil, err
			}
		}
		returned = append(returned, raw)
	}
	var err error
	zoo["factors"], err = json.Marshal(returned)
	if err != nil {
		return nil, err
	}
	zoo["factors_total"] = json.RawMessage(strconv.Itoa(len(factors)))
	zoo["factors_returned"] = json.RawMessage(strconv.Itoa(len(returned)))
	return json.Marshal(zoo)
}

func (s *Server) handleFactorMiningOverview(c *gin.Context) {
	dir := factorMiningDir()
	errors := gin.H{}
	read := func(name string, zoo bool) json.RawMessage {
		path := filepath.Join(dir, name)
		var data json.RawMessage
		maxSize := int64(factorMiningMaxFileSize)
		if zoo {
			data = readFactorMiningZoo(path)
			maxSize = factorMiningMaxZooFileSize
		} else {
			data = readFactorMiningJSON(path)
		}
		if data == nil {
			if code := reportReadFailure(path, maxSize); code != "" {
				errors[name] = code
			}
		}
		return data
	}
	body := gin.H{
		"status":   read("status.json", false),
		"zoo":      gin.H{"crypto": read("crypto/zoo.json", true), "us": read("us/zoo.json", true), "hk": read("hk/zoo.json", true)},
		"ensemble": gin.H{"crypto": read("crypto/ensemble.json", false), "us": read("us/ensemble.json", false), "hk": read("hk/ensemble.json", false)},
		"qlib":     gin.H{"crypto": read("crypto/qlib_summary.json", false), "us": read("us/qlib_summary.json", false), "hk": read("hk/qlib_summary.json", false)},
	}
	if len(errors) > 0 {
		body["errors"] = errors
	}
	c.JSON(http.StatusOK, body)
}

func (s *Server) handleFactorMiningRuns(c *gin.Context) {
	limit, err := strconv.Atoi(c.Query("limit"))
	if err != nil || limit <= 0 {
		limit = 50
	}
	if limit > 500 {
		limit = 500
	}
	runs := make([]json.RawMessage, 0, limit)
	path := filepath.Join(factorMiningDir(), "runs.jsonl")
	errors := gin.H{}
	data := readFactorMiningFile(path)
	if data == nil {
		if code := reportReadFailure(path, factorMiningMaxFileSize); code != "" {
			errors["runs"] = code
		}
	}
	if len(data) > 0 {
		// A terminal newline ends the last record; it is not an extra line.
		data = bytes.TrimSuffix(data, []byte("\n"))
		// The log is append-only: reverse the last limit physical lines to
		// return newest first. Bad lines do not pull older records into view.
		skipped := 0
		for seen, end := 0, len(data); seen < limit && end > 0; seen++ {
			start := bytes.LastIndexByte(data[:end], '\n') + 1
			line := bytes.TrimSpace(data[start:end])
			end = start - 1
			if !json.Valid(line) {
				skipped++
				continue
			}
			runs = append(runs, json.RawMessage(line))
		}
		if skipped > 0 {
			logger.Warnf("[factor-mining] Skipped %d invalid JSON lines in %s", skipped, path)
			errors["runs"] = "invalid_records"
		}
	}
	body := gin.H{"runs": runs}
	if len(errors) > 0 {
		body["errors"] = errors
	}
	c.JSON(http.StatusOK, body)
}

var (
	factorMiningLLMConfigMu     sync.Mutex
	factorMiningProviderPattern = regexp.MustCompile(`^[a-z0-9][a-z0-9_-]{0,31}$`)
)

type factorMiningLLMConfig struct {
	Enabled         bool    `json:"enabled"`
	Provider        string  `json:"provider"`
	ModelID         string  `json:"model_id"`
	ModelName       string  `json:"model_name"`
	CustomModelName string  `json:"custom_model_name"`
	UpdatedAt       *string `json:"updated_at"`
}

type factorMiningLLMModel struct {
	ID              string `json:"id"`
	Name            string `json:"name"`
	Provider        string `json:"provider"`
	Enabled         bool   `json:"enabled"`
	CustomModelName string `json:"custom_model_name"`
	CustomAPIURL    string `json:"custom_api_url"`
	HasAPIKey       bool   `json:"has_api_key"`
}

type updateFactorMiningLLMConfigRequest struct {
	Enabled  bool   `json:"enabled"`
	Provider string `json:"provider"`
	ModelID  string `json:"model_id"`
}

func defaultFactorMiningLLMConfig() factorMiningLLMConfig {
	return factorMiningLLMConfig{
		Enabled:  true,
		Provider: "openai",
	}
}

func (s *Server) listFactorMiningUserModels(userID string) ([]*store.AIModel, error) {
	if s.store == nil {
		return nil, nil
	}
	return s.store.AIModel().List(userID)
}

func projectFactorMiningLLMModels(models []*store.AIModel) []factorMiningLLMModel {
	out := make([]factorMiningLLMModel, 0, len(models))
	for _, m := range models {
		if m == nil {
			continue
		}
		out = append(out, factorMiningLLMModel{
			ID:              m.ID,
			Name:            m.Name,
			Provider:        m.Provider,
			Enabled:         m.Enabled,
			CustomModelName: m.CustomModelName,
			CustomAPIURL:    m.CustomAPIURL,
			HasAPIKey:       strings.TrimSpace(string(m.APIKey)) != "",
		})
	}
	return out
}

func readFactorMiningLLMConfig(path string) (factorMiningLLMConfig, string) {
	cfg := defaultFactorMiningLLMConfig()
	data := readFactorMiningFile(path)
	if data == nil {
		return cfg, reportReadFailure(path, factorMiningMaxFileSize)
	}
	trimmed := bytes.TrimSpace(data)
	if !bytes.HasPrefix(trimmed, []byte("{")) {
		logger.Warnf("[factor-mining] Invalid JSON in %s", path)
		return defaultFactorMiningLLMConfig(), "invalid_or_unreadable"
	}
	if err := json.Unmarshal(trimmed, &cfg); err != nil {
		logger.Warnf("[factor-mining] Invalid JSON in %s: %v", path, err)
		return defaultFactorMiningLLMConfig(), "invalid_or_unreadable"
	}
	return cfg, ""
}

func writeFactorMiningLLMConfigAtomic(path string, cfg factorMiningLLMConfig) error {
	data, err := json.MarshalIndent(cfg, "", "  ")
	if err != nil {
		return err
	}
	data = append(data, '\n')
	dir := filepath.Dir(path)
	if err := os.MkdirAll(dir, 0755); err != nil {
		return err
	}
	f, err := os.CreateTemp(dir, ".llm_config-*")
	if err != nil {
		return err
	}
	tmpPath := f.Name()
	defer os.Remove(tmpPath)
	if _, err := f.Write(data); err != nil {
		_ = f.Close()
		return err
	}
	if err := f.Sync(); err != nil {
		_ = f.Close()
		return err
	}
	if err := f.Close(); err != nil {
		return err
	}
	return os.Rename(tmpPath, path)
}

func (s *Server) handleGetFactorMiningLLMConfig(c *gin.Context) {
	userID := c.GetString("user_id")
	dbModels, err := s.listFactorMiningUserModels(userID)
	if err != nil {
		SafeInternalError(c, "List AI models", err)
		return
	}
	path := filepath.Join(factorMiningDir(), "llm_config.json")
	cfg, errCode := readFactorMiningLLMConfig(path)
	body := gin.H{
		"config": cfg,
		"models": projectFactorMiningLLMModels(dbModels),
	}
	if errCode != "" {
		body["errors"] = gin.H{"llm_config": errCode}
	}
	c.JSON(http.StatusOK, body)
}

func (s *Server) handleUpdateFactorMiningLLMConfig(c *gin.Context) {
	var req updateFactorMiningLLMConfigRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		SafeBadRequest(c, "Invalid request body")
		return
	}

	userID := c.GetString("user_id")
	dbModels, err := s.listFactorMiningUserModels(userID)
	if err != nil {
		SafeInternalError(c, "List AI models", err)
		return
	}

	modelID := strings.TrimSpace(req.ModelID)
	provider := strings.TrimSpace(req.Provider)
	cfg := factorMiningLLMConfig{
		Enabled: req.Enabled,
		ModelID: modelID,
	}

	if modelID != "" {
		var selected *store.AIModel
		for _, m := range dbModels {
			if m != nil && m.ID == modelID {
				selected = m
				break
			}
		}
		if selected == nil {
			SafeNotFound(c, "AI model")
			return
		}
		if req.Enabled && (!selected.Enabled || strings.TrimSpace(string(selected.APIKey)) == "") {
			SafeBadRequest(c, "Selected AI model must be enabled with an API key / 所选 AI 模型必须已启用并配置 API Key")
			return
		}
		cfg.Provider = selected.Provider
		cfg.ModelName = selected.Name
		cfg.CustomModelName = selected.CustomModelName
	} else {
		if req.Enabled && provider == "" {
			SafeBadRequest(c, "model_id or provider is required when enabled / 启用时必须指定模型或 provider")
			return
		}
		if provider != "" && !factorMiningProviderPattern.MatchString(provider) {
			SafeBadRequest(c, "Invalid provider name / 无效的 provider 名称")
			return
		}
		cfg.Provider = provider
	}

	updatedAt := time.Now().UTC().Format(time.RFC3339)
	cfg.UpdatedAt = &updatedAt

	path := filepath.Join(factorMiningDir(), "llm_config.json")
	factorMiningLLMConfigMu.Lock()
	err = writeFactorMiningLLMConfigAtomic(path, cfg)
	factorMiningLLMConfigMu.Unlock()
	if err != nil {
		SafeInternalError(c, "Save factor mining LLM config", err)
		return
	}

	c.JSON(http.StatusOK, gin.H{
		"config": cfg,
		"models": projectFactorMiningLLMModels(dbModels),
	})
}
