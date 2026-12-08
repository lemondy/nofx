package api

import (
	"bytes"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/gin-gonic/gin"

	"nofx/auth"
	"nofx/logger"
	"nofx/manager"
	"nofx/store"
)

func promotionTestRouter() *gin.Engine {
	gin.SetMode(gin.TestMode)
	r := gin.New()
	s := &Server{}
	r.GET("/api/promotion/report", s.handlePromotionReport)
	return r
}

func promotionTestGet(t *testing.T, r *gin.Engine, query string) *httptest.ResponseRecorder {
	t.Helper()
	rec := httptest.NewRecorder()
	r.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/api/promotion/report"+query, nil))
	if rec.Code != http.StatusOK {
		t.Fatalf("GET report: %d %s", rec.Code, rec.Body.String())
	}
	if rec.Header().Get("Content-Type") != "application/json; charset=utf-8" {
		t.Fatalf("unexpected content type: %s", rec.Header().Get("Content-Type"))
	}
	return rec
}

func TestPromotionReportVerbatim(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("PROMOTION_DIR", dir)
	t.Setenv("FACTOR_MINING_DIR", t.TempDir())
	data := " {\n\"generated_at\":\"2026-10-20T00:00:00Z\",\"pairs\":[{\"id\":\"候选\",\"verdict\":\"ready\",\"future\":9007199254740993,\"precise\":0.1234567890123456789}]}\n"
	writeFactorMiningTestFile(t, dir, "report.json", data)
	if got := promotionTestGet(t, promotionTestRouter(), "").Body.String(); got != data {
		t.Fatalf("report was changed: got %s, want %s", got, data)
	}
}

func TestPromotionReportUnavailable(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("PROMOTION_DIR", dir)
	var logs bytes.Buffer
	oldOutput := logger.Log.Out
	logger.Log.SetOutput(&logs)
	t.Cleanup(func() { logger.Log.SetOutput(oldOutput) })
	r := promotionTestRouter()
	for _, data := range []string{"missing", "", `{"partial":`, `{} {}`, "not JSON"} {
		t.Run(data, func(t *testing.T) {
			if data != "missing" {
				writeFactorMiningTestFile(t, dir, "report.json", data)
			}
			want := `{"pairs":[],"generated_at":null}`
			if data != "missing" {
				want = `{"pairs":[],"generated_at":null,"errors":{"report":"invalid_or_unreadable"}}`
			}
			assertFactorMiningJSON(t, promotionTestGet(t, r, "").Body.Bytes(), want)
		})
	}
	if count := strings.Count(logs.String(), "Invalid JSON in"); count != 4 {
		t.Fatalf("want one warning per corrupt report, got %d: %s", count, logs.String())
	}
	// Opening a directory succeeds on Unix, but reading it must fall back too.
	if err := os.Remove(filepath.Join(dir, "report.json")); err != nil {
		t.Fatal(err)
	}
	if err := os.Mkdir(filepath.Join(dir, "report.json"), 0755); err != nil {
		t.Fatal(err)
	}
	assertFactorMiningJSON(t, promotionTestGet(t, r, "").Body.Bytes(), `{"pairs":[],"generated_at":null,"errors":{"report":"read_failed"}}`)
}

func TestPromotionReportSizeLimit(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("PROMOTION_DIR", dir)
	r := promotionTestRouter()
	oversized := `{"padding":"` + strings.Repeat("x", promotionMaxFileSize) + `"}`
	writeFactorMiningTestFile(t, dir, "report.json", oversized)
	assertFactorMiningJSON(t, promotionTestGet(t, r, "").Body.Bytes(), `{"pairs":[],"generated_at":null,"errors":{"report":"too_large"}}`)
	atLimit := `{"padding":"` + strings.Repeat("x", promotionMaxFileSize-len(`{"padding":""}`)) + `"}`
	writeFactorMiningTestFile(t, dir, "report.json", atLimit)
	if got := promotionTestGet(t, r, "").Body.String(); got != atLimit {
		t.Fatalf("8 MiB report was not preserved: got %d bytes", len(got))
	}
}

func TestPromotionDirectoryAndFixedPath(t *testing.T) {
	t.Chdir(t.TempDir())
	t.Setenv("PROMOTION_DIR", "")
	t.Setenv("FACTOR_MINING_DIR", t.TempDir())
	writeFactorMiningTestFile(t, "data/promotion", "report.json", `{"directory":"default"}`)
	r := promotionTestRouter()
	assertFactorMiningJSON(t, promotionTestGet(t, r, "").Body.Bytes(), `{"directory":"default"}`)
	dir := t.TempDir()
	t.Setenv("PROMOTION_DIR", dir)
	writeFactorMiningTestFile(t, dir, "report.json", `{"directory":"override"}`)
	query := "?path=../../report.json&dir=../../&file=../../report.json"
	assertFactorMiningJSON(t, promotionTestGet(t, r, query).Body.Bytes(), `{"directory":"override"}`)
}

func TestPromotionRouteRequiresLoginAndHasSchema(t *testing.T) {
	t.Setenv("PROMOTION_DIR", t.TempDir())
	t.Setenv("FACTOR_MINING_DIR", t.TempDir())
	srv, _, token, _, _ := idorFixture(t)
	oldRegistry := append([]RouteDoc(nil), routeRegistry...)
	t.Cleanup(func() { routeRegistry = oldRegistry })
	srv.router = gin.New()
	srv.cryptoHandler = NewCryptoHandler(nil)
	srv.setupRoutes()
	for _, header := range []string{"", "invalid", "Bearer invalid", "Bearer " + token} {
		req := httptest.NewRequest(http.MethodGet, "/api/promotion/report", nil)
		if header != "" {
			req.Header.Set("Authorization", header)
		}
		rec := httptest.NewRecorder()
		srv.router.ServeHTTP(rec, req)
		want := http.StatusUnauthorized
		if header == "Bearer "+token {
			want = http.StatusOK
		}
		if rec.Code != want {
			t.Fatalf("GET report: got %d, want %d: %s", rec.Code, want, rec.Body.String())
		}
	}
	for _, route := range routeRegistry {
		if route.Method == http.MethodGet && route.Path == "/api/promotion/report" && route.Schema != "" {
			return
		}
	}
	t.Fatal("promotion report route is missing schema registration")
}

func promotionLifecycleTestSetup(t *testing.T) (*Server, *gin.Engine, string, string, string, string) {
	t.Helper()
	gin.SetMode(gin.TestMode)
	promDir := t.TempDir()
	fmDir := t.TempDir()
	t.Setenv("PROMOTION_DIR", promDir)
	t.Setenv("FACTOR_MINING_DIR", fmDir)

	st, err := store.NewWithConfig(store.DBConfig{
		Type: store.DBTypeSQLite,
		Path: filepath.Join(t.TempDir(), "promo.db"),
	})
	if err != nil {
		t.Fatalf("store: %v", err)
	}
	t.Cleanup(func() {
		time.Sleep(15 * time.Millisecond)
		_ = st.Close()
	})

	auth.JWTSecret = []byte("test-jwt-secret-at-least-32-bytes-long")
	userA, userB := "promo-user-a", "promo-user-b"
	for _, uid := range []string{userA, userB} {
		if err := st.User().Create(&store.User{ID: uid, Email: uid + "@test.com"}); err != nil {
			t.Fatalf("create user %s: %v", uid, err)
		}
	}
	stratA := &store.Strategy{
		ID:     "strat-live-a",
		UserID: userA,
		Name:   "Live Strategy A",
		Config: `{"indicators":{"enable_factor_ensemble":false},"risk_control":{"max_positions":3}}`,
	}
	if err := st.Strategy().Create(stratA); err != nil {
		t.Fatalf("create stratA: %v", err)
	}
	stratFQA := &store.Strategy{
		ID:     "strat-fq-live-a",
		UserID: userA,
		Name:   "FQ Live A",
		Config: `{"strategy_type":"factor_quant","factor_quant_config":{"market":"us"}}`,
	}
	if err := st.Strategy().Create(stratFQA); err != nil {
		t.Fatalf("create stratFQA: %v", err)
	}

	if err := st.Trader().Create(&store.Trader{
		ID: "trader-live-a", UserID: userA, Name: "Live A", StrategyID: stratA.ID,
	}); err != nil {
		t.Fatalf("create trader-live-a: %v", err)
	}
	if err := st.Trader().Create(&store.Trader{
		ID: "trader-fq-live-a", UserID: userA, Name: "FQ Live A", StrategyID: stratFQA.ID,
	}); err != nil {
		t.Fatalf("create trader-fq-live-a: %v", err)
	}
	if err := st.Trader().Create(&store.Trader{
		ID: "trader-live-b", UserID: userB, Name: "Live B",
	}); err != nil {
		t.Fatalf("create trader-live-b: %v", err)
	}

	srv := &Server{store: st, traderManager: manager.NewTraderManager()}
	r := gin.New()
	protected := r.Group("/api", srv.authMiddleware())
	protected.GET("/promotion/report", srv.handlePromotionReport)
	protected.GET("/promotion/lifecycle", srv.handlePromotionLifecycle)
	protected.POST("/promotion/pairs/:id/approve", srv.handlePromotionApprove)
	protected.POST("/promotion/pairs/:id/rollback", srv.handlePromotionRollback)

	tokA, err := auth.GenerateJWT(userA, "a@test.com")
	if err != nil {
		t.Fatalf("jwt A: %v", err)
	}
	tokB, err := auth.GenerateJWT(userB, "b@test.com")
	if err != nil {
		t.Fatalf("jwt B: %v", err)
	}
	return srv, r, tokA, tokB, promDir, fmDir
}

func doPromoReq(t *testing.T, r *gin.Engine, method, path, token, body string) *httptest.ResponseRecorder {
	t.Helper()
	var bodyReader *bytes.Reader
	if body != "" {
		bodyReader = bytes.NewReader([]byte(body))
	} else {
		bodyReader = bytes.NewReader(nil)
	}
	req := httptest.NewRequest(method, path, bodyReader)
	if token != "" {
		req.Header.Set("Authorization", "Bearer "+token)
	}
	if body != "" {
		req.Header.Set("Content-Type", "application/json")
	}
	rec := httptest.NewRecorder()
	r.ServeHTTP(rec, req)
	return rec
}

func TestPromotionLifecycleEndpointDefaultsAndLoaded(t *testing.T) {
	_, r, tokA, _, promDir, fmDir := promotionLifecycleTestSetup(t)

	// Unauthenticated blocked
	if rec := doPromoReq(t, r, http.MethodGet, "/api/promotion/lifecycle", "", ""); rec.Code != http.StatusUnauthorized {
		t.Fatalf("expected 401, got %d", rec.Code)
	}

	// Empty defaults when files missing
	rec := doPromoReq(t, r, http.MethodGet, "/api/promotion/lifecycle", tokA, "")
	if rec.Code != http.StatusOK {
		t.Fatalf("GET lifecycle defaults: %d %s", rec.Code, rec.Body.String())
	}
	var defBody map[string]any
	if err := json.Unmarshal(rec.Body.Bytes(), &defBody); err != nil {
		t.Fatalf("unmarshal defaults: %v", err)
	}
	if _, ok := defBody["lifecycle_status"]; !ok {
		t.Fatalf("missing lifecycle_status in %v", defBody)
	}
	if _, ok := defBody["fq_report"]; !ok {
		t.Fatalf("missing fq_report in %v", defBody)
	}

	// Populated files returned cleanly
	writeFactorMiningTestFile(t, fmDir, "lifecycle_status.json", `{"markets":{"crypto":{"stage":"paper_validation","s1_passed":true}},"ready_count":1}`)
	writeFactorMiningTestFile(t, promDir, "fq_report.json", `{"generated_at":"2026-12-06T03:00:00Z","pairs":[{"id":"fq-1","verdict":"pass"}]}`)
	rec2 := doPromoReq(t, r, http.MethodGet, "/api/promotion/lifecycle", tokA, "")
	if rec2.Code != http.StatusOK || !strings.Contains(rec2.Body.String(), `"paper_validation"`) || !strings.Contains(rec2.Body.String(), `"fq-1"`) {
		t.Fatalf("GET lifecycle populated failed: %d %s", rec2.Code, rec2.Body.String())
	}
}

func TestPromotionApproveAndRollbackLLMAndFQ(t *testing.T) {
	srv, r, tokA, tokB, promDir, fmDir := promotionLifecycleTestSetup(t)

	writeFactorMiningTestFile(t, promDir, "pairs.json", `{
  "pairs": [
    {
      "id": "pair-ready",
      "title": "Factor Ensemble",
      "feature": "indicators.enable_factor_ensemble",
      "feature_value": true,
      "candidate_trader_id": "cand-a",
      "control_trader_id": "ctrl-a",
      "live_trader_id": "trader-live-a",
      "started_at": "2026-11-01T00:00:00Z"
    },
    {
      "id": "pair-hold",
      "title": "Hold Pair",
      "feature": "indicators.enable_factor_ensemble",
      "feature_value": true,
      "live_trader_id": "trader-live-a"
    },
    {
      "id": "pair-nolive",
      "title": "No Live",
      "feature": "indicators.enable_factor_ensemble",
      "feature_value": true
    }
  ]
}`)
	writeFactorMiningTestFile(t, promDir, "report.json", `{
  "generated_at": "2026-12-06T03:00:00Z",
  "pairs": [
    {"id": "pair-ready", "verdict": "ready"},
    {"id": "pair-hold", "verdict": "hold"},
    {"id": "pair-nolive", "verdict": "ready"}
  ]
}`)

	// 1. Auth & IDOR checks
	if rec := doPromoReq(t, r, http.MethodPost, "/api/promotion/pairs/pair-ready/approve", "", ""); rec.Code != http.StatusUnauthorized {
		t.Fatalf("want 401, got %d", rec.Code)
	}
	if rec := doPromoReq(t, r, http.MethodPost, "/api/promotion/pairs/pair-ready/approve", tokB, ""); rec.Code != http.StatusForbidden {
		t.Fatalf("want 403 IDOR reject, got %d: %s", rec.Code, rec.Body.String())
	}
	if rec := doPromoReq(t, r, http.MethodPost, "/api/promotion/pairs/does-not-exist/approve", tokA, ""); rec.Code != http.StatusNotFound {
		t.Fatalf("want 404, got %d", rec.Code)
	}
	if rec := doPromoReq(t, r, http.MethodPost, "/api/promotion/pairs/pair-nolive/approve", tokA, ""); rec.Code != http.StatusBadRequest {
		t.Fatalf("want 400 missing live_trader_id, got %d: %s", rec.Code, rec.Body.String())
	}
	if rec := doPromoReq(t, r, http.MethodPost, "/api/promotion/pairs/pair-hold/approve", tokA, ""); rec.Code != http.StatusBadRequest {
		t.Fatalf("want 400 hold verdict, got %d: %s", rec.Code, rec.Body.String())
	}

	// 2. Rollback before promote -> 400
	if rec := doPromoReq(t, r, http.MethodPost, "/api/promotion/pairs/pair-ready/rollback", tokA, `{"reason":"too early"}`); rec.Code != http.StatusBadRequest {
		t.Fatalf("want 400 before promote, got %d: %s", rec.Code, rec.Body.String())
	}

	// 3. Approve eligible LLM pair
	rec := doPromoReq(t, r, http.MethodPost, "/api/promotion/pairs/pair-ready/approve", tokA, "")
	if rec.Code != http.StatusOK {
		t.Fatalf("approve failed: %d %s", rec.Code, rec.Body.String())
	}
	var appResp map[string]any
	if err := json.Unmarshal(rec.Body.Bytes(), &appResp); err != nil {
		t.Fatalf("unmarshal approve: %v", err)
	}
	backupPath, _ := appResp["backup_path"].(string)
	if backupPath == "" {
		t.Fatalf("expected backup_path for file-backed SQLite DB")
	}
	if _, err := os.Stat(backupPath); err != nil {
		t.Fatalf("backup file missing at %s: %v", backupPath, err)
	}
	promotedAt, _ := time.Parse(time.RFC3339, appResp["promoted_at"].(string))
	holdbackUntil, _ := time.Parse(time.RFC3339, appResp["holdback_until"].(string))
	if holdbackUntil.Sub(promotedAt) != 28*24*time.Hour {
		t.Fatalf("expected 28d holdback, got %v", holdbackUntil.Sub(promotedAt))
	}

	stratAfter, err := srv.store.Strategy().Get("promo-user-a", "strat-live-a")
	if err != nil {
		t.Fatalf("get strat: %v", err)
	}
	if !strings.Contains(stratAfter.Config, `"enable_factor_ensemble":true`) {
		t.Fatalf("strategy config not patched: %s", stratAfter.Config)
	}
	versions, err := srv.store.Strategy().ListConfigVersions("strat-live-a")
	if err != nil || len(versions) < 2 || versions[len(versions)-1].Source != "promote" {
		t.Fatalf("expected promote version row, got %+v err=%v", versions, err)
	}

	// Re-approve -> 409
	if rec2 := doPromoReq(t, r, http.MethodPost, "/api/promotion/pairs/pair-ready/approve", tokA, ""); rec2.Code != http.StatusConflict {
		t.Fatalf("want 409 on double approve, got %d", rec2.Code)
	}

	// 4. Rollback -> restores original config + records rollback version
	rbRec := doPromoReq(t, r, http.MethodPost, "/api/promotion/pairs/pair-ready/rollback", tokA, `{"reason":"manual check"}`)
	if rbRec.Code != http.StatusOK {
		t.Fatalf("rollback failed: %d %s", rbRec.Code, rbRec.Body.String())
	}
	stratRestored, err := srv.store.Strategy().Get("promo-user-a", "strat-live-a")
	if err != nil {
		t.Fatalf("get restored strat: %v", err)
	}
	if !strings.Contains(stratRestored.Config, `"enable_factor_ensemble":false`) {
		t.Fatalf("strategy config not restored: %s", stratRestored.Config)
	}
	versions2, err := srv.store.Strategy().ListConfigVersions("strat-live-a")
	if err != nil || versions2[len(versions2)-1].Source != "rollback" {
		t.Fatalf("expected rollback version row, got %+v err=%v", versions2, err)
	}
	// Re-rollback -> 409
	if rbRec2 := doPromoReq(t, r, http.MethodPost, "/api/promotion/pairs/pair-ready/rollback", tokA, ""); rbRec2.Code != http.StatusConflict {
		t.Fatalf("want 409 on double rollback, got %d", rbRec2.Code)
	}

	// 5. Factor-quant pair with candidate_targets swaps & restores quant_targets.json
	oldTargets := `{"version":1,"market":"us","status":"ok","weights":{"AAPLBUSDT":0.2}}`
	candTargets := `{"version":1,"market":"us","status":"ok","weights":{"NVDABUSDT":0.5}}`
	writeFactorMiningTestFile(t, fmDir, "us/quant_targets.json", oldTargets)
	writeFactorMiningTestFile(t, fmDir, "us/quant_targets_candidate.json", candTargets)
	candPath := filepath.Join(fmDir, "us/quant_targets_candidate.json")
	writeFactorMiningTestFile(t, promDir, "fq_pairs.json", `{"pairs":[{"id":"fq-us-cand","live_trader_id":"trader-fq-live-a","candidate_targets":"`+strings.ReplaceAll(candPath, `\`, `\\`)+`"}]}`)
	writeFactorMiningTestFile(t, promDir, "fq_report.json", `{"pairs":[{"id":"fq-us-cand","verdict":"pass"}]}`)

	if fqApp := doPromoReq(t, r, http.MethodPost, "/api/promotion/pairs/fq-us-cand/approve", tokA, ""); fqApp.Code != http.StatusOK {
		t.Fatalf("fq approve failed: %d %s", fqApp.Code, fqApp.Body.String())
	}
	liveGot, err := os.ReadFile(filepath.Join(fmDir, "us/quant_targets.json"))
	if err != nil || string(liveGot) != candTargets {
		t.Fatalf("live quant_targets.json not updated: got %s err=%v", string(liveGot), err)
	}
	if fqRb := doPromoReq(t, r, http.MethodPost, "/api/promotion/pairs/fq-us-cand/rollback", tokA, `{"reason":"fq rollback"}`); fqRb.Code != http.StatusOK {
		t.Fatalf("fq rollback failed: %d %s", fqRb.Code, fqRb.Body.String())
	}
	restoredGot, err := os.ReadFile(filepath.Join(fmDir, "us/quant_targets.json"))
	if err != nil || string(restoredGot) != oldTargets {
		t.Fatalf("live quant_targets.json not restored: got %s err=%v", string(restoredGot), err)
	}
}

func TestPromotionPathValidationDefaultStrategyAndMissingPriorTargetsRollback(t *testing.T) {
	srv, r, tokA, _, promDir, fmDir := promotionLifecycleTestSetup(t)

	// Default strategy must be rejected with 409 before any DB backup or file mutation.
	if err := srv.store.Strategy().Create(&store.Strategy{
		ID:        "strat-default",
		UserID:    "promo-user-a",
		Name:      "Default Strat",
		IsDefault: true,
		Config:    `{"indicators":{"enable_factor_ensemble":false}}`,
	}); err != nil {
		t.Fatalf("create default strat: %v", err)
	}
	if err := srv.store.Trader().Create(&store.Trader{
		ID: "trader-default-strat", UserID: "promo-user-a", Name: "Default", StrategyID: "strat-default",
	}); err != nil {
		t.Fatalf("create trader: %v", err)
	}

	// External targets_path strategy must be rejected with 400.
	outsidePath := filepath.Join(t.TempDir(), "evil.json")
	if err := os.WriteFile(outsidePath, []byte(`{"version":1,"market":"us","status":"ok","weights":{}}`), 0600); err != nil {
		t.Fatal(err)
	}
	if err := srv.store.Strategy().Create(&store.Strategy{
		ID:     "strat-evil-path",
		UserID: "promo-user-a",
		Name:   "Evil Path",
		Config: `{"strategy_type":"factor_quant","factor_quant_config":{"market":"us","targets_path":"` + strings.ReplaceAll(outsidePath, `\`, `\\`) + `"}}`,
	}); err != nil {
		t.Fatalf("create evil strat: %v", err)
	}
	if err := srv.store.Trader().Create(&store.Trader{
		ID: "trader-evil-path", UserID: "promo-user-a", Name: "Evil", StrategyID: "strat-evil-path",
	}); err != nil {
		t.Fatalf("create evil trader: %v", err)
	}

	candTargets := `{"version":1,"market":"crypto","status":"ok","weights":{"BTCUSDT":0.5}}`
	writeFactorMiningTestFile(t, fmDir, "crypto/quant_targets_candidate.json", candTargets)

	writeFactorMiningTestFile(t, promDir, "pairs.json", `{
  "pairs": [
    {"id":"p-default","feature":"indicators.enable_factor_ensemble","feature_value":true,"live_trader_id":"trader-default-strat"}
  ]
}`)
	writeFactorMiningTestFile(t, promDir, "report.json", `{"pairs":[{"id":"p-default","verdict":"ready"}]}`)
	writeFactorMiningTestFile(t, promDir, "fq_pairs.json", `{
  "pairs": [
    {"id":"fq-traversal","live_trader_id":"trader-fq-live-a","candidate_targets":"../outside.json"},
    {"id":"fq-evil-live-path","live_trader_id":"trader-evil-path","candidate_targets":"data/factor_mining/crypto/quant_targets_candidate.json"},
    {"id":"fq-no-prior","live_trader_id":"trader-fq-live-a","candidate_targets":"data/factor_mining/crypto/quant_targets_candidate.json"}
  ]
}`)
	writeFactorMiningTestFile(t, promDir, "fq_report.json", `{
  "pairs": [
    {"id":"fq-traversal","verdict":"pass"},
    {"id":"fq-evil-live-path","verdict":"pass"},
    {"id":"fq-no-prior","verdict":"pass"}
  ]
}`)

	// 1. Default strategy -> 409 Conflict and NO backups created
	if rec := doPromoReq(t, r, http.MethodPost, "/api/promotion/pairs/p-default/approve", tokA, ""); rec.Code != http.StatusConflict {
		t.Fatalf("expected 409 for IsDefault strategy, got %d: %s", rec.Code, rec.Body.String())
	}
	if entries, _ := os.ReadDir(filepath.Join(promDir, "backups")); len(entries) != 0 {
		t.Fatalf("expected zero backups on rejected default strategy, got %d", len(entries))
	}

	// 2. Traversal candidate_targets -> 400 Bad Request
	if rec := doPromoReq(t, r, http.MethodPost, "/api/promotion/pairs/fq-traversal/approve", tokA, ""); rec.Code != http.StatusBadRequest {
		t.Fatalf("expected 400 for traversal candidate_targets, got %d: %s", rec.Code, rec.Body.String())
	}

	// 3. External live targets_path -> 400 Bad Request
	if rec := doPromoReq(t, r, http.MethodPost, "/api/promotion/pairs/fq-evil-live-path/approve", tokA, ""); rec.Code != http.StatusBadRequest {
		t.Fatalf("expected 400 for outside targets_path, got %d: %s", rec.Code, rec.Body.String())
	}

	// 4. Relative "data/factor_mining/..." resolves inside FACTOR_MINING_DIR regardless of CWD,
	// and when no prior quant_targets.json existed, rollback REMOVES it cleanly.
	liveCryptoTargets := filepath.Join(fmDir, "us/quant_targets.json")
	_ = os.Remove(liveCryptoTargets)
	appRec := doPromoReq(t, r, http.MethodPost, "/api/promotion/pairs/fq-no-prior/approve", tokA, "")
	if appRec.Code != http.StatusOK {
		t.Fatalf("fq-no-prior approve failed: %d %s", appRec.Code, appRec.Body.String())
	}
	if !strings.Contains(appRec.Body.String(), `"previous_targets_existed":false`) {
		t.Fatalf("expected previous_targets_existed:false in response: %s", appRec.Body.String())
	}
	if _, err := os.Stat(liveCryptoTargets); err != nil {
		t.Fatalf("expected live targets created at %s: %v", liveCryptoTargets, err)
	}

	rbRec := doPromoReq(t, r, http.MethodPost, "/api/promotion/pairs/fq-no-prior/rollback", tokA, `{"reason":"no prior"}`)
	if rbRec.Code != http.StatusOK {
		t.Fatalf("fq-no-prior rollback failed: %d %s", rbRec.Code, rbRec.Body.String())
	}
	if _, err := os.Stat(liveCryptoTargets); !os.IsNotExist(err) {
		t.Fatalf("expected live targets removed on rollback when no prior file existed, got err=%v", err)
	}
}
