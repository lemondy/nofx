package api

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"syscall"
	"time"

	"github.com/gin-gonic/gin"
	"gorm.io/gorm"

	"nofx/logger"
	"nofx/store"
)

const (
	promotionMaxFileSize = 8 << 20 // 8 MiB per report.
	promotionHoldbackDur = 28 * 24 * time.Hour
)

var promotionFileMu sync.RWMutex

func promotionDir() string {
	if dir := os.Getenv("PROMOTION_DIR"); dir != "" {
		return dir
	}
	return "data/promotion"
}

// readPromotionFile only receives a server-defined path, never request input.
// Bound both the initial size and the read in case the file grows meanwhile.
func readPromotionFile(path string) []byte {
	f, err := os.Open(path)
	if err != nil {
		if !os.IsNotExist(err) {
			logger.Warnf("[promotion] Cannot open %s: %v", path, err)
		}
		return nil
	}
	defer f.Close()
	info, err := f.Stat()
	if err != nil {
		logger.Warnf("[promotion] Cannot stat %s: %v", path, err)
		return nil
	}
	if info.Size() > promotionMaxFileSize {
		logger.Warnf("[promotion] Ignoring %s: exceeds 8 MiB", path)
		return nil
	}
	data, err := io.ReadAll(io.LimitReader(f, promotionMaxFileSize+1))
	if err != nil {
		logger.Warnf("[promotion] Cannot read %s: %v", path, err)
		return nil
	}
	if len(data) > promotionMaxFileSize {
		logger.Warnf("[promotion] Ignoring %s: exceeds 8 MiB", path)
		return nil
	}
	return data
}

func readValidPromotionJSON(path string) json.RawMessage {
	data := readPromotionFile(path)
	if data == nil {
		return nil
	}
	if !json.Valid(data) {
		logger.Warnf("[promotion] Invalid JSON in %s", path)
		return nil
	}
	return json.RawMessage(bytes.TrimSpace(data))
}

func withPromotionSharedLock(dir string, fn func()) {
	promotionFileMu.RLock()
	defer promotionFileMu.RUnlock()

	if info, err := os.Stat(dir); err == nil && info.IsDir() {
		lockPath := filepath.Join(dir, ".pairs.lock")
		if f, err := os.OpenFile(lockPath, os.O_CREATE|os.O_RDWR, 0600); err == nil {
			defer f.Close()
			if err := syscall.Flock(int(f.Fd()), syscall.LOCK_SH); err == nil {
				defer func() { _ = syscall.Flock(int(f.Fd()), syscall.LOCK_UN) }()
			}
		}
	}
	fn()
}

func (s *Server) handlePromotionReport(c *gin.Context) {
	promDir := promotionDir()
	path := filepath.Join(promDir, "report.json")
	var data []byte
	var fqReport, fqPairs, lifecycle, beatsLive json.RawMessage
	withPromotionSharedLock(promDir, func() {
		data = readPromotionFile(path)
		if data != nil && !json.Valid(data) {
			logger.Warnf("[promotion] Invalid JSON in %s", path)
			data = nil
		}
		if data != nil {
			fqReport = readValidPromotionJSON(filepath.Join(promDir, "fq_report.json"))
			fqPairs = readValidPromotionJSON(filepath.Join(promDir, "fq_pairs.json"))
			lifecycle = readValidPromotionJSON(filepath.Join(factorMiningDir(), "lifecycle_status.json"))
			beatsLive = readValidPromotionJSON(filepath.Join(promDir, "beats_live_status.json"))
		}
	})

	if data == nil {
		if code := reportReadFailure(path, promotionMaxFileSize); code != "" {
			c.JSON(http.StatusOK, gin.H{"pairs": []any{}, "generated_at": nil, "errors": gin.H{"report": code}})
			return
		}
		data = []byte(`{"pairs":[],"generated_at":null}`)
		withPromotionSharedLock(promDir, func() {
			fqReport = readValidPromotionJSON(filepath.Join(promDir, "fq_report.json"))
			fqPairs = readValidPromotionJSON(filepath.Join(promDir, "fq_pairs.json"))
			lifecycle = readValidPromotionJSON(filepath.Join(factorMiningDir(), "lifecycle_status.json"))
			beatsLive = readValidPromotionJSON(filepath.Join(promDir, "beats_live_status.json"))
		})
	}

	// Preserve report.json verbatim when no lifecycle / factor-quant sidecar exists.
	if fqReport == nil && fqPairs == nil && lifecycle == nil && beatsLive == nil {
		c.Data(http.StatusOK, "application/json; charset=utf-8", data)
		return
	}

	var obj map[string]json.RawMessage
	if err := json.Unmarshal(data, &obj); err != nil || obj == nil {
		c.Data(http.StatusOK, "application/json; charset=utf-8", data)
		return
	}
	if fqReport != nil {
		if _, exists := obj["fq_report"]; !exists {
			obj["fq_report"] = fqReport
		}
	}
	if fqPairs != nil {
		if _, exists := obj["fq_pairs"]; !exists {
			obj["fq_pairs"] = fqPairs
		}
	}
	if lifecycle != nil {
		if _, exists := obj["lifecycle"]; !exists {
			obj["lifecycle"] = lifecycle
		}
		if _, exists := obj["lifecycle_status"]; !exists {
			obj["lifecycle_status"] = lifecycle
		}
	}
	if beatsLive != nil {
		if _, exists := obj["beats_live"]; !exists {
			obj["beats_live"] = beatsLive
		}
	}
	merged, err := json.Marshal(obj)
	if err != nil {
		c.Data(http.StatusOK, "application/json; charset=utf-8", data)
		return
	}
	c.Data(http.StatusOK, "application/json; charset=utf-8", merged)
}

func (s *Server) handlePromotionLifecycle(c *gin.Context) {
	promDir := promotionDir()
	var lifecycleRaw, fqReportRaw, fqPairsRaw json.RawMessage
	withPromotionSharedLock(promDir, func() {
		lifecycleRaw = readValidPromotionJSON(filepath.Join(factorMiningDir(), "lifecycle_status.json"))
		fqReportRaw = readValidPromotionJSON(filepath.Join(promDir, "fq_report.json"))
		fqPairsRaw = readValidPromotionJSON(filepath.Join(promDir, "fq_pairs.json"))
	})
	if lifecycleRaw == nil {
		lifecycleRaw = json.RawMessage(`{"markets":{},"ready_for_approval":[],"ready_count":0}`)
	}
	if fqReportRaw == nil {
		fqReportRaw = json.RawMessage(`{"pairs":[],"generated_at":null}`)
	}
	resp := gin.H{
		"lifecycle_status": lifecycleRaw,
		"fq_report":        fqReportRaw,
	}
	if fqPairsRaw != nil {
		resp["fq_pairs"] = fqPairsRaw
	}
	c.JSON(http.StatusOK, resp)
}

// reportReadFailure is called only after a reader failed. Missing files are an
// expected initial state; existing unreadable/corrupt reports are explicit errors.
func reportReadFailure(path string, maxSize int64) string {
	info, err := os.Stat(path)
	if os.IsNotExist(err) {
		return ""
	}
	if err != nil || info.IsDir() {
		return "read_failed"
	}
	if info.Size() > maxSize {
		return "too_large"
	}
	return "invalid_or_unreadable"
}

func withPromotionFileLock(dir string, fn func() error) error {
	promotionFileMu.Lock()
	defer promotionFileMu.Unlock()

	if err := os.MkdirAll(dir, 0755); err != nil {
		return err
	}
	lockPath := filepath.Join(dir, ".pairs.lock")
	f, err := os.OpenFile(lockPath, os.O_CREATE|os.O_RDWR, 0600)
	if err != nil {
		return err
	}
	defer f.Close()
	if err := syscall.Flock(int(f.Fd()), syscall.LOCK_EX); err != nil {
		return err
	}
	defer func() { _ = syscall.Flock(int(f.Fd()), syscall.LOCK_UN) }()
	return fn()
}

func atomicWriteFile(path string, data []byte) error {
	dir := filepath.Dir(path)
	if err := os.MkdirAll(dir, 0755); err != nil {
		return err
	}
	tmp, err := os.CreateTemp(dir, "."+filepath.Base(path)+".*.tmp")
	if err != nil {
		return err
	}
	tmpName := tmp.Name()
	cleanup := true
	defer func() {
		if cleanup {
			_ = os.Remove(tmpName)
		}
	}()
	if _, err := tmp.Write(data); err != nil {
		_ = tmp.Close()
		return err
	}
	if err := tmp.Sync(); err != nil {
		_ = tmp.Close()
		return err
	}
	if err := tmp.Close(); err != nil {
		return err
	}
	if err := os.Rename(tmpName, path); err != nil {
		return err
	}
	cleanup = false
	return nil
}

func decodeJSONUseNumber(raw []byte, target any) error {
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.UseNumber()
	return dec.Decode(target)
}

func marshalIndentedJSON(doc any) ([]byte, error) {
	b, err := json.MarshalIndent(doc, "", "  ")
	if err != nil {
		return nil, err
	}
	return append(b, '\n'), nil
}

type promotionPairDoc struct {
	filePath   string
	reportName string
	doc        map[string]any
	pairs      []any
	index      int
	pair       map[string]any
}

func locatePromotionPair(promDir, pairID string) (*promotionPairDoc, error) {
	candidates := []struct {
		fileName   string
		reportName string
	}{
		{"pairs.json", "report.json"},
		{"fq_pairs.json", "fq_report.json"},
	}
	for _, cand := range candidates {
		path := filepath.Join(promDir, cand.fileName)
		raw := readPromotionFile(path)
		if raw == nil {
			continue
		}
		var doc map[string]any
		if err := decodeJSONUseNumber(raw, &doc); err != nil || doc == nil {
			continue
		}
		pairsRaw, ok := doc["pairs"].([]any)
		if !ok {
			continue
		}
		for idx, item := range pairsRaw {
			pairMap, ok := item.(map[string]any)
			if !ok {
				continue
			}
			if stringVal(pairMap["id"]) == pairID {
				return &promotionPairDoc{
					filePath:   path,
					reportName: cand.reportName,
					doc:        doc,
					pairs:      pairsRaw,
					index:      idx,
					pair:       pairMap,
				}, nil
			}
		}
	}
	return nil, os.ErrNotExist
}

func stringVal(v any) string {
	s, _ := v.(string)
	return strings.TrimSpace(s)
}

func boolVal(v any) (bool, bool) {
	b, ok := v.(bool)
	return b, ok
}

func lookupPromotionVerdict(promDir, primaryReport, pairID string) string {
	secondary := "fq_report.json"
	if primaryReport == "fq_report.json" {
		secondary = "report.json"
	}
	for _, name := range []string{primaryReport, secondary} {
		raw := readPromotionFile(filepath.Join(promDir, name))
		if raw == nil {
			continue
		}
		var doc map[string]any
		if err := decodeJSONUseNumber(raw, &doc); err != nil || doc == nil {
			continue
		}
		pairsRaw, ok := doc["pairs"].([]any)
		if !ok {
			continue
		}
		for _, item := range pairsRaw {
			pairMap, ok := item.(map[string]any)
			if !ok {
				continue
			}
			if stringVal(pairMap["id"]) == pairID {
				return stringVal(pairMap["verdict"])
			}
		}
	}
	return ""
}

func syncPromotionReportFields(promDir, primaryReport, pairID string, patch map[string]any) {
	path := filepath.Join(promDir, primaryReport)
	raw := readPromotionFile(path)
	if raw == nil {
		return
	}
	var doc map[string]any
	if err := decodeJSONUseNumber(raw, &doc); err != nil || doc == nil {
		return
	}
	pairsRaw, ok := doc["pairs"].([]any)
	if !ok {
		return
	}
	updated := false
	for _, item := range pairsRaw {
		pairMap, ok := item.(map[string]any)
		if !ok || stringVal(pairMap["id"]) != pairID {
			continue
		}
		for k, v := range patch {
			pairMap[k] = v
		}
		updated = true
	}
	if updated {
		if encoded, err := marshalIndentedJSON(doc); err == nil {
			if err := atomicWriteFile(path, encoded); err != nil {
				logger.Warnf("[promotion] Failed to sync %s: %v", path, err)
			}
		}
	}
}

func isEligiblePromotionVerdict(verdict string) bool {
	switch verdict {
	case "promote", "ready", "pass":
		return true
	default:
		return false
	}
}

func patchJSONDotPath(rawConfig, dotPath string, value any) (string, error) {
	parts := strings.Split(dotPath, ".")
	if len(parts) == 0 {
		return "", fmt.Errorf("feature path must not be empty")
	}
	for _, p := range parts {
		if p == "" || strings.TrimSpace(p) != p {
			return "", fmt.Errorf("feature path must be a non-empty dot path: %q", dotPath)
		}
	}
	var root map[string]any
	if err := decodeJSONUseNumber([]byte(rawConfig), &root); err != nil || root == nil {
		return "", fmt.Errorf("source strategy config must be a JSON object")
	}
	cur := root
	for i := 0; i < len(parts)-1; i++ {
		key := parts[i]
		existing, exists := cur[key]
		if !exists {
			next := map[string]any{}
			cur[key] = next
			cur = next
			continue
		}
		next, ok := existing.(map[string]any)
		if !ok {
			return "", fmt.Errorf("intermediate node %q must be a JSON object", key)
		}
		cur = next
	}
	cur[parts[len(parts)-1]] = value
	encoded, err := json.Marshal(root)
	if err != nil {
		return "", err
	}
	return string(encoded), nil
}

func sanitizePromotionID(id string) string {
	var b strings.Builder
	for _, r := range id {
		if (r >= 'a' && r <= 'z') || (r >= 'A' && r <= 'Z') || (r >= '0' && r <= '9') || r == '-' || r == '_' {
			b.WriteRune(r)
		} else {
			b.WriteByte('_')
		}
	}
	if b.Len() == 0 {
		return "pair"
	}
	return b.String()
}

// evalPathWithPrefix resolves symlinks on the longest existing ancestor of path
// so containment checks work even when leaf files/subdirs don't exist yet (and
// normalize macOS /var -> /private/var).
func evalPathWithPrefix(path string) (string, error) {
	abs, err := filepath.Abs(path)
	if err != nil {
		return "", err
	}
	var suffix []string
	cur := abs
	for {
		realPath, err := filepath.EvalSymlinks(cur)
		if err == nil {
			for i := len(suffix) - 1; i >= 0; i-- {
				realPath = filepath.Join(realPath, suffix[i])
			}
			return realPath, nil
		}
		if !os.IsNotExist(err) {
			return "", err
		}
		parent := filepath.Dir(cur)
		if parent == cur {
			return abs, nil
		}
		suffix = append(suffix, filepath.Base(cur))
		cur = parent
	}
}

// resolveTargetsPathSafe anchors relative paths to FACTOR_MINING_DIR (stripping
// an optional "data/factor_mining/" prefix so repo-relative specs match
// FACTOR_MINING_DIR independent of process CWD), rejects ".." traversal, and
// verifies the resolved target (including symlinks) remains inside FACTOR_MINING_DIR.
func resolveTargetsPathSafe(rawPath string) (string, error) {
	trimmed := strings.TrimSpace(rawPath)
	if trimmed == "" || strings.ContainsRune(trimmed, 0) {
		return "", fmt.Errorf("targets path must not be empty")
	}
	for _, seg := range strings.Split(filepath.ToSlash(trimmed), "/") {
		if seg == ".." {
			return "", fmt.Errorf("targets path must not contain '..' traversal: %q", rawPath)
		}
	}
	cleaned := filepath.Clean(trimmed)
	if cleaned == ".." || strings.HasPrefix(cleaned, ".."+string(filepath.Separator)) {
		return "", fmt.Errorf("targets path escapes base directory: %q", rawPath)
	}

	fmAbs, err := filepath.Abs(factorMiningDir())
	if err != nil {
		return "", fmt.Errorf("resolve factor mining dir: %w", err)
	}

	var candidate string
	if filepath.IsAbs(cleaned) {
		candidate = cleaned
	} else {
		sl := filepath.ToSlash(cleaned)
		if sl == "data/factor_mining" {
			return "", fmt.Errorf("targets path must point to a file inside factor_mining dir: %q", rawPath)
		}
		if strings.HasPrefix(sl, "data/factor_mining/") {
			candidate = filepath.Join(fmAbs, strings.TrimPrefix(sl, "data/factor_mining/"))
		} else {
			candidate = filepath.Join(fmAbs, cleaned)
		}
	}

	fmReal, err := evalPathWithPrefix(fmAbs)
	if err != nil {
		return "", fmt.Errorf("resolve factor mining real path: %w", err)
	}
	candReal, err := evalPathWithPrefix(candidate)
	if err != nil {
		return "", fmt.Errorf("resolve targets real path: %w", err)
	}
	rel, err := filepath.Rel(fmReal, candReal)
	if err != nil || rel == "." || rel == ".." || strings.HasPrefix(rel, ".."+string(filepath.Separator)) {
		return "", fmt.Errorf("targets path %q is outside allowed factor_mining directory", rawPath)
	}
	return candidate, nil
}

func resolveLiveTargetsPath(strategy *store.Strategy, candidateDoc map[string]any) (string, error) {
	if strategy != nil {
		if parsed, err := strategy.ParseConfig(); err == nil && parsed != nil && parsed.FactorQuantConfig != nil {
			if tp := strings.TrimSpace(parsed.FactorQuantConfig.TargetsPath); tp != "" {
				return resolveTargetsPathSafe(tp)
			}
			if mkt := strings.TrimSpace(parsed.FactorQuantConfig.Market); mkt != "" {
				return resolveTargetsPathSafe(filepath.Join(mkt, "quant_targets.json"))
			}
		}
	}
	market := stringVal(candidateDoc["market"])
	if market == "" {
		market = store.FactorQuantMarketCrypto
	}
	return resolveTargetsPathSafe(filepath.Join(market, "quant_targets.json"))
}

func backupPromotionDB(st *store.Store, promDir, prefix, pairID string, now time.Time) (string, error) {
	if st == nil || st.GormDB() == nil {
		return "", nil
	}
	if st.DBType() != store.DBTypeSQLite {
		return "", nil
	}
	type dbListRow struct {
		Seq  int    `gorm:"column:seq"`
		Name string `gorm:"column:name"`
		File string `gorm:"column:file"`
	}
	var rows []dbListRow
	if err := st.GormDB().Raw("PRAGMA database_list").Scan(&rows).Error; err == nil {
		hasFile := false
		for _, r := range rows {
			if r.Name == "main" && strings.TrimSpace(r.File) != "" {
				hasFile = true
				break
			}
		}
		if !hasFile {
			// :memory: SQLite DB in tests
			return "", nil
		}
	}

	backupDir := filepath.Join(promDir, "backups")
	if err := os.MkdirAll(backupDir, 0755); err != nil {
		return "", err
	}
	backupPath := filepath.Join(
		backupDir,
		fmt.Sprintf("nofx-%s-%s-%s.sqlite3", prefix, sanitizePromotionID(pairID), now.UTC().Format("20060102T150405Z")),
	)
	if err := st.BackupTo(backupPath); err != nil {
		return "", err
	}
	return backupPath, nil
}

func (s *Server) verifyPromotionOwnership(userID string, pair map[string]any) (*store.Trader, *store.Strategy, int, string) {
	liveTraderID := stringVal(pair["live_trader_id"])
	if liveTraderID == "" {
		return nil, nil, http.StatusBadRequest, "pair has no live_trader_id bound; bind live_trader_id first"
	}
	liveTrader, err := s.store.Trader().GetByID(liveTraderID)
	if err != nil {
		if errors.Is(err, gorm.ErrRecordNotFound) {
			return nil, nil, http.StatusNotFound, "live trader not found"
		}
		return nil, nil, http.StatusInternalServerError, "failed to load live trader"
	}
	if liveTrader.UserID != userID {
		return nil, nil, http.StatusForbidden, "forbidden: live trader belongs to another user"
	}
	if candTraderID := stringVal(pair["candidate_trader_id"]); candTraderID != "" {
		candTrader, err := s.store.Trader().GetByID(candTraderID)
		if err != nil {
			if !errors.Is(err, gorm.ErrRecordNotFound) {
				return nil, nil, http.StatusInternalServerError, "failed to load candidate trader"
			}
		} else if candTrader.UserID != userID {
			return nil, nil, http.StatusForbidden, "forbidden: candidate trader belongs to another user"
		}
	}
	if liveTrader.StrategyID == "" {
		return nil, nil, http.StatusBadRequest, "live trader has no strategy bound"
	}
	strategy, err := s.store.Strategy().Get(userID, liveTrader.StrategyID)
	if err != nil {
		if errors.Is(err, gorm.ErrRecordNotFound) {
			return nil, nil, http.StatusNotFound, "live strategy not found"
		}
		return nil, nil, http.StatusInternalServerError, "failed to load live strategy"
	}
	if strategy.IsDefault {
		return nil, nil, http.StatusConflict, "cannot mutate system default strategy; bind a user-owned strategy to the live trader"
	}
	return liveTrader, strategy, http.StatusOK, ""
}

func (s *Server) applyStrategyConfigWithHistory(strategy *store.Strategy, userID, fromConfig, toConfig, source string) error {
	latest, err := s.store.Strategy().Get(userID, strategy.ID)
	if err != nil {
		return err
	}
	updated := &store.Strategy{
		ID:            latest.ID,
		UserID:        userID,
		Name:          latest.Name,
		Description:   latest.Description,
		Config:        toConfig,
		IsPublic:      latest.IsPublic,
		ConfigVisible: latest.ConfigVisible,
	}
	if err := s.store.Strategy().Update(updated, latest.UpdatedAt); err != nil {
		return err
	}
	if err := s.store.Strategy().RecordConfigChange(latest.ID, fromConfig, latest.UpdatedAt.UnixMilli(), toConfig, source); err != nil {
		logger.Warnf("[promotion] RecordConfigChange failed for %s (%s): %v", latest.ID, source, err)
	}
	return nil
}

func (s *Server) triggerAsyncTraderReload(userID, traderID, action string) {
	if s.traderManager == nil {
		return
	}
	go func() {
		logger.Infof("🔄 Promotion %s — reloading live trader %s in background", action, traderID)
		s.removeTraderForReload(userID, traderID)
		if err := s.traderManager.LoadUserTradersFromStore(s.store, userID); err != nil {
			logger.Warnf("[promotion] Failed to reload trader %s after %s: %v", traderID, action, err)
		}
	}()
}

type promotionHTTPResult struct {
	status  int
	payload gin.H
}

func (s *Server) handlePromotionApprove(c *gin.Context) {
	userID := c.GetString("user_id")
	if userID == "" {
		c.JSON(http.StatusUnauthorized, gin.H{"error": "unauthorized"})
		return
	}
	pairID := strings.TrimSpace(c.Param("id"))
	if pairID == "" {
		c.JSON(http.StatusBadRequest, gin.H{"error": "missing pair id"})
		return
	}

	promDir := promotionDir()
	now := time.Now().UTC()
	var res promotionHTTPResult
	var reloadTraderID string

	err := withPromotionFileLock(promDir, func() error {
		located, err := locatePromotionPair(promDir, pairID)
		if err != nil {
			if errors.Is(err, os.ErrNotExist) {
				res = promotionHTTPResult{http.StatusNotFound, gin.H{"error": "promotion pair not found"}}
				return nil
			}
			res = promotionHTTPResult{http.StatusInternalServerError, gin.H{"error": err.Error()}}
			return nil
		}
		pair := located.pair

		liveTrader, strategy, code, msg := s.verifyPromotionOwnership(userID, pair)
		if code != http.StatusOK {
			res = promotionHTTPResult{code, gin.H{"error": msg}}
			return nil
		}

		if stringVal(pair["ended_at"]) != "" {
			res = promotionHTTPResult{http.StatusConflict, gin.H{"error": "pair has already ended"}}
			return nil
		}
		if stringVal(pair["rolled_back_at"]) != "" {
			res = promotionHTTPResult{http.StatusConflict, gin.H{"error": "pair has already been rolled back"}}
			return nil
		}
		if stringVal(pair["promoted_at"]) != "" {
			res = promotionHTTPResult{http.StatusConflict, gin.H{"error": "pair has already been promoted"}}
			return nil
		}

		verdict := lookupPromotionVerdict(promDir, located.reportName, pairID)
		if !isEligiblePromotionVerdict(verdict) {
			res = promotionHTTPResult{
				http.StatusBadRequest,
				gin.H{"error": fmt.Sprintf("pair verdict is %q; require promote, ready, or pass", verdict)},
			}
			return nil
		}

		oldConfig := strategy.Config
		oldUpdatedAtMs := strategy.UpdatedAt.UnixMilli()
		newConfig := oldConfig

		if feature := stringVal(pair["feature"]); feature != "" {
			if featureVal, ok := pair["feature_value"]; ok {
				patched, err := patchJSONDotPath(oldConfig, feature, featureVal)
				if err != nil {
					res = promotionHTTPResult{http.StatusBadRequest, gin.H{"error": fmt.Sprintf("patch config failed: %v", err)}}
					return nil
				}
				newConfig = patched
			}
		}

		var candBytes, prevTargetsBytes []byte
		var liveTargetsPath, prevTargetsBackup string
		var prevTargetsExisted bool
		hasTargetsSwap := false

		if rawCandTargets := stringVal(pair["candidate_targets"]); rawCandTargets != "" {
			candTargetsPath, err := resolveTargetsPathSafe(rawCandTargets)
			if err != nil {
				res = promotionHTTPResult{http.StatusBadRequest, gin.H{"error": fmt.Sprintf("invalid candidate_targets path: %v", err)}}
				return nil
			}
			candBytes, err = os.ReadFile(candTargetsPath)
			if err != nil {
				res = promotionHTTPResult{http.StatusBadRequest, gin.H{"error": fmt.Sprintf("cannot read candidate_targets: %v", err)}}
				return nil
			}
			var candDoc map[string]any
			if err := decodeJSONUseNumber(candBytes, &candDoc); err != nil || candDoc == nil {
				res = promotionHTTPResult{http.StatusBadRequest, gin.H{"error": "candidate_targets is invalid JSON"}}
				return nil
			}
			if num, ok := candDoc["version"].(json.Number); !ok || num.String() != "1" {
				res = promotionHTTPResult{http.StatusBadRequest, gin.H{"error": "candidate_targets must be schema version 1"}}
				return nil
			}
			liveTargetsPath, err = resolveLiveTargetsPath(strategy, candDoc)
			if err != nil {
				res = promotionHTTPResult{http.StatusBadRequest, gin.H{"error": fmt.Sprintf("invalid live targets_path: %v", err)}}
				return nil
			}
			if _, statErr := os.Stat(liveTargetsPath); statErr == nil {
				prevTargetsBytes, err = os.ReadFile(liveTargetsPath)
				if err != nil {
					res = promotionHTTPResult{http.StatusInternalServerError, gin.H{"error": fmt.Sprintf("failed to read existing live quant_targets: %v", err)}}
					return nil
				}
				prevTargetsExisted = true
				prevTargetsBackup = filepath.Join(
					filepath.Dir(liveTargetsPath),
					fmt.Sprintf("quant_targets.backup.%s.%s.json", sanitizePromotionID(pairID), now.Format("20060102T150405Z")),
				)
			} else if !os.IsNotExist(statErr) {
				res = promotionHTTPResult{http.StatusInternalServerError, gin.H{"error": fmt.Sprintf("cannot stat live quant_targets: %v", statErr)}}
				return nil
			}
			hasTargetsSwap = true
		}

		backupPath, err := backupPromotionDB(s.store, promDir, "pre-promote", pairID, now)
		if err != nil {
			res = promotionHTTPResult{http.StatusInternalServerError, gin.H{"error": fmt.Sprintf("database backup failed: %v", err)}}
			return nil
		}

		// Step 1: Update DB strategy config first.
		dbMutated := false
		if newConfig != oldConfig {
			updated := &store.Strategy{
				ID:            strategy.ID,
				UserID:        userID,
				Name:          strategy.Name,
				Description:   strategy.Description,
				Config:        newConfig,
				IsPublic:      strategy.IsPublic,
				ConfigVisible: strategy.ConfigVisible,
			}
			if err := s.store.Strategy().Update(updated, strategy.UpdatedAt); err != nil {
				if errors.Is(err, store.ErrStrategyConflict) {
					res = promotionHTTPResult{http.StatusConflict, gin.H{"error": "strategy changed concurrently; retry"}}
					return nil
				}
				res = promotionHTTPResult{http.StatusInternalServerError, gin.H{"error": fmt.Sprintf("failed to update strategy: %v", err)}}
				return nil
			}
			if err := s.store.Strategy().RecordConfigChange(strategy.ID, oldConfig, oldUpdatedAtMs, newConfig, "promote"); err != nil {
				logger.Warnf("[promotion] RecordConfigChange failed for %s: %v", strategy.ID, err)
			}
			dbMutated = true
		}

		revertDB := func() {
			if !dbMutated {
				return
			}
			if rerr := s.applyStrategyConfigWithHistory(strategy, userID, newConfig, oldConfig, "promote_revert"); rerr != nil {
				logger.Warnf("[promotion] Failed to revert DB strategy %s: %v", strategy.ID, rerr)
			}
		}

		// Step 2: Write targets backup (if prior file existed) and new live targets.
		if hasTargetsSwap {
			if prevTargetsExisted {
				if err := atomicWriteFile(prevTargetsBackup, prevTargetsBytes); err != nil {
					revertDB()
					res = promotionHTTPResult{http.StatusInternalServerError, gin.H{"error": fmt.Sprintf("failed to backup live quant_targets: %v", err)}}
					return nil
				}
			}
			if err := atomicWriteFile(liveTargetsPath, candBytes); err != nil {
				if prevTargetsExisted && prevTargetsBackup != "" {
					_ = os.Remove(prevTargetsBackup)
				}
				revertDB()
				res = promotionHTTPResult{http.StatusInternalServerError, gin.H{"error": fmt.Sprintf("failed to write live quant_targets: %v", err)}}
				return nil
			}
		}

		revertTargets := func() {
			if !hasTargetsSwap {
				return
			}
			if prevTargetsExisted {
				if rerr := atomicWriteFile(liveTargetsPath, prevTargetsBytes); rerr != nil {
					logger.Warnf("[promotion] Failed to restore quant_targets %s: %v", liveTargetsPath, rerr)
				}
			} else {
				if rerr := os.Remove(liveTargetsPath); rerr != nil && !os.IsNotExist(rerr) {
					logger.Warnf("[promotion] Failed to remove new quant_targets %s: %v", liveTargetsPath, rerr)
				}
			}
		}

		// Step 3: Persist promotion state in pairs.json / fq_pairs.json.
		promotedAt := now.Format(time.RFC3339)
		holdbackUntil := now.Add(promotionHoldbackDur).Format(time.RFC3339)
		pair["promoted_at"] = promotedAt
		pair["holdback_until"] = holdbackUntil
		pair["live_backup_config"] = oldConfig
		if backupPath != "" {
			pair["backup_db_path"] = backupPath
		}
		if hasTargetsSwap {
			pair["live_targets_path"] = liveTargetsPath
			pair["previous_targets_existed"] = prevTargetsExisted
			if prevTargetsBackup != "" {
				pair["previous_targets_backup"] = prevTargetsBackup
			}
		}

		encoded, err := marshalIndentedJSON(located.doc)
		if err != nil {
			revertTargets()
			revertDB()
			res = promotionHTTPResult{http.StatusInternalServerError, gin.H{"error": fmt.Sprintf("failed to encode pairs document: %v", err)}}
			return nil
		}
		if err := atomicWriteFile(located.filePath, encoded); err != nil {
			revertTargets()
			revertDB()
			res = promotionHTTPResult{http.StatusInternalServerError, gin.H{"error": fmt.Sprintf("failed to save pairs file: %v", err)}}
			return nil
		}
		syncPromotionReportFields(promDir, located.reportName, pairID, map[string]any{
			"promoted_at":    promotedAt,
			"holdback_until": holdbackUntil,
		})

		reloadTraderID = liveTrader.ID
		res = promotionHTTPResult{
			http.StatusOK,
			gin.H{
				"message":        "promoted",
				"pair":           pair,
				"promoted_at":    promotedAt,
				"holdback_until": holdbackUntil,
				"backup_path":    backupPath,
			},
		}
		return nil
	})
	if err != nil {
		c.JSON(http.StatusInternalServerError, gin.H{"error": err.Error()})
		return
	}
	if res.status == http.StatusOK && reloadTraderID != "" {
		s.triggerAsyncTraderReload(userID, reloadTraderID, "approve")
	}
	c.JSON(res.status, res.payload)
}

type promotionRollbackReq struct {
	Reason string `json:"reason"`
}

func (s *Server) handlePromotionRollback(c *gin.Context) {
	userID := c.GetString("user_id")
	if userID == "" {
		c.JSON(http.StatusUnauthorized, gin.H{"error": "unauthorized"})
		return
	}
	pairID := strings.TrimSpace(c.Param("id"))
	if pairID == "" {
		c.JSON(http.StatusBadRequest, gin.H{"error": "missing pair id"})
		return
	}

	var req promotionRollbackReq
	if c.Request != nil && c.Request.Body != nil {
		if err := c.ShouldBindJSON(&req); err != nil && !errors.Is(err, io.EOF) {
			c.JSON(http.StatusBadRequest, gin.H{"error": "invalid request body"})
			return
		}
	}
	reason := strings.TrimSpace(req.Reason)

	promDir := promotionDir()
	now := time.Now().UTC()
	var res promotionHTTPResult
	var reloadTraderID string

	err := withPromotionFileLock(promDir, func() error {
		located, err := locatePromotionPair(promDir, pairID)
		if err != nil {
			if errors.Is(err, os.ErrNotExist) {
				res = promotionHTTPResult{http.StatusNotFound, gin.H{"error": "promotion pair not found"}}
				return nil
			}
			res = promotionHTTPResult{http.StatusInternalServerError, gin.H{"error": err.Error()}}
			return nil
		}
		pair := located.pair

		liveTrader, strategy, code, msg := s.verifyPromotionOwnership(userID, pair)
		if code != http.StatusOK {
			res = promotionHTTPResult{code, gin.H{"error": msg}}
			return nil
		}

		if stringVal(pair["promoted_at"]) == "" {
			res = promotionHTTPResult{http.StatusBadRequest, gin.H{"error": "pair has not been promoted yet"}}
			return nil
		}
		if stringVal(pair["rolled_back_at"]) != "" {
			res = promotionHTTPResult{http.StatusConflict, gin.H{"error": "pair has already been rolled back"}}
			return nil
		}

		backupConfig := stringVal(pair["live_backup_config"])
		prevTargetsBackupRaw := stringVal(pair["previous_targets_backup"])
		liveTargetsRaw := stringVal(pair["live_targets_path"])
		prevExistedVal, hasPrevExistedFlag := boolVal(pair["previous_targets_existed"])
		prevExisted := prevExistedVal
		if !hasPrevExistedFlag {
			// Legacy compatibility: if flag omitted, treat presence of backup file as existed=true.
			prevExisted = prevTargetsBackupRaw != ""
		}

		var liveTargetsPath, prevTargetsBackup string
		if liveTargetsRaw != "" {
			liveTargetsPath, err = resolveTargetsPathSafe(liveTargetsRaw)
			if err != nil {
				res = promotionHTTPResult{http.StatusBadRequest, gin.H{"error": fmt.Sprintf("invalid live_targets_path: %v", err)}}
				return nil
			}
		}
		if prevExisted && prevTargetsBackupRaw != "" {
			prevTargetsBackup, err = resolveTargetsPathSafe(prevTargetsBackupRaw)
			if err != nil {
				res = promotionHTTPResult{http.StatusBadRequest, gin.H{"error": fmt.Sprintf("invalid previous_targets_backup: %v", err)}}
				return nil
			}
		}

		hasTargetsRollback := liveTargetsPath != "" && (!prevExisted || prevTargetsBackup != "")
		if backupConfig == "" && !hasTargetsRollback {
			res = promotionHTTPResult{http.StatusBadRequest, gin.H{"error": "no backup config or targets available for rollback"}}
			return nil
		}

		var prevTargetsBytes, currentTargetsBytes []byte
		var currentTargetsExisted bool
		if hasTargetsRollback {
			if _, statErr := os.Stat(liveTargetsPath); statErr == nil {
				currentTargetsBytes, err = os.ReadFile(liveTargetsPath)
				if err != nil {
					res = promotionHTTPResult{http.StatusInternalServerError, gin.H{"error": fmt.Sprintf("failed to read current quant_targets: %v", err)}}
					return nil
				}
				currentTargetsExisted = true
			} else if !os.IsNotExist(statErr) {
				res = promotionHTTPResult{http.StatusInternalServerError, gin.H{"error": fmt.Sprintf("failed to stat current quant_targets: %v", statErr)}}
				return nil
			}
			if prevExisted {
				prevTargetsBytes, err = os.ReadFile(prevTargetsBackup)
				if err != nil {
					res = promotionHTTPResult{http.StatusInternalServerError, gin.H{"error": fmt.Sprintf("failed to read targets backup: %v", err)}}
					return nil
				}
			}
		}

		backupPath, err := backupPromotionDB(s.store, promDir, "pre-rollback", pairID, now)
		if err != nil {
			res = promotionHTTPResult{http.StatusInternalServerError, gin.H{"error": fmt.Sprintf("database backup failed: %v", err)}}
			return nil
		}

		currentConfig := strategy.Config
		currentUpdatedAtMs := strategy.UpdatedAt.UnixMilli()
		dbMutated := false
		if backupConfig != "" && backupConfig != currentConfig {
			updated := &store.Strategy{
				ID:            strategy.ID,
				UserID:        userID,
				Name:          strategy.Name,
				Description:   strategy.Description,
				Config:        backupConfig,
				IsPublic:      strategy.IsPublic,
				ConfigVisible: strategy.ConfigVisible,
			}
			if err := s.store.Strategy().Update(updated, strategy.UpdatedAt); err != nil {
				if errors.Is(err, store.ErrStrategyConflict) {
					res = promotionHTTPResult{http.StatusConflict, gin.H{"error": "strategy changed concurrently; retry"}}
					return nil
				}
				res = promotionHTTPResult{http.StatusInternalServerError, gin.H{"error": fmt.Sprintf("failed to restore strategy config: %v", err)}}
				return nil
			}
			if err := s.store.Strategy().RecordConfigChange(strategy.ID, currentConfig, currentUpdatedAtMs, backupConfig, "rollback"); err != nil {
				logger.Warnf("[promotion] RecordConfigChange failed for rollback %s: %v", strategy.ID, err)
			}
			dbMutated = true
		}

		revertDB := func() {
			if !dbMutated {
				return
			}
			if rerr := s.applyStrategyConfigWithHistory(strategy, userID, backupConfig, currentConfig, "rollback_revert"); rerr != nil {
				logger.Warnf("[promotion] Failed to revert DB rollback for %s: %v", strategy.ID, rerr)
			}
		}

		if hasTargetsRollback {
			if prevExisted {
				if err := atomicWriteFile(liveTargetsPath, prevTargetsBytes); err != nil {
					revertDB()
					res = promotionHTTPResult{http.StatusInternalServerError, gin.H{"error": fmt.Sprintf("failed to restore quant_targets: %v", err)}}
					return nil
				}
			} else {
				if err := os.Remove(liveTargetsPath); err != nil && !os.IsNotExist(err) {
					revertDB()
					res = promotionHTTPResult{http.StatusInternalServerError, gin.H{"error": fmt.Sprintf("failed to remove promoted quant_targets: %v", err)}}
					return nil
				}
			}
		}

		revertTargets := func() {
			if !hasTargetsRollback {
				return
			}
			if currentTargetsExisted {
				if rerr := atomicWriteFile(liveTargetsPath, currentTargetsBytes); rerr != nil {
					logger.Warnf("[promotion] Failed to revert quant_targets %s: %v", liveTargetsPath, rerr)
				}
			} else {
				_ = os.Remove(liveTargetsPath)
			}
		}

		rolledBackAt := now.Format(time.RFC3339)
		pair["rolled_back_at"] = rolledBackAt
		if reason != "" {
			pair["rollback_reason"] = reason
		}
		if backupPath != "" {
			pair["rollback_backup_db_path"] = backupPath
		}

		encoded, err := marshalIndentedJSON(located.doc)
		if err != nil {
			revertTargets()
			revertDB()
			res = promotionHTTPResult{http.StatusInternalServerError, gin.H{"error": fmt.Sprintf("failed to encode pairs document: %v", err)}}
			return nil
		}
		if err := atomicWriteFile(located.filePath, encoded); err != nil {
			revertTargets()
			revertDB()
			res = promotionHTTPResult{http.StatusInternalServerError, gin.H{"error": fmt.Sprintf("failed to save pairs file: %v", err)}}
			return nil
		}
		syncPatch := map[string]any{"rolled_back_at": rolledBackAt}
		if reason != "" {
			syncPatch["rollback_reason"] = reason
		}
		syncPromotionReportFields(promDir, located.reportName, pairID, syncPatch)

		reloadTraderID = liveTrader.ID
		res = promotionHTTPResult{
			http.StatusOK,
			gin.H{
				"message":        "rolled_back",
				"pair":           pair,
				"rolled_back_at": rolledBackAt,
				"backup_path":    backupPath,
			},
		}
		return nil
	})
	if err != nil {
		c.JSON(http.StatusInternalServerError, gin.H{"error": err.Error()})
		return
	}
	if res.status == http.StatusOK && reloadTraderID != "" {
		s.triggerAsyncTraderReload(userID, reloadTraderID, "rollback")
	}
	c.JSON(res.status, res.payload)
}
