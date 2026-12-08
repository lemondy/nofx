package api

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/gin-gonic/gin"

	"nofx/config"
	"nofx/manager"
	"nofx/store"
)

func aiModelTestRouter(t *testing.T, st *store.Store, userID string) *gin.Engine {
	t.Helper()
	gin.SetMode(gin.TestMode)
	r := gin.New()
	s := &Server{store: st}
	r.PUT("/api/models", func(c *gin.Context) {
		c.Set("user_id", userID)
		s.handleUpdateModelConfigs(c)
	})
	return r
}

func TestHandleUpdateModelConfigsLoopbackAndDuplicateAliasOrder(t *testing.T) {
	oldEnc := config.Get().TransportEncryption
	config.Get().TransportEncryption = false
	t.Cleanup(func() { config.Get().TransportEncryption = oldEnc })

	const userID = "u1"
	st, err := store.New(filepath.Join(t.TempDir(), "models.db"))
	if err != nil {
		t.Fatalf("store.New: %v", err)
	}
	if err := st.AIModel().Create(userID, userID+"_custom", "custom AI", "custom", false, "", ""); err != nil {
		t.Fatalf("Create custom seed: %v", err)
	}

	router := aiModelTestRouter(t, st, userID)

	// 1. Default policy rejects 127.0.0.1 with detailed error message.
	t.Setenv("NOFX_LAN_ALLOWLIST", "")
	badBody := `{"models":{"custom":{"enabled":true,"api_key":"sk-test","custom_api_url":"http://127.0.0.1:3425/v1","custom_model_name":"group/nofx-decision"}}}`
	req := httptest.NewRequest(http.MethodPut, "/api/models", strings.NewReader(badBody))
	rec := httptest.NewRecorder()
	router.ServeHTTP(rec, req)
	if rec.Code != http.StatusBadRequest {
		t.Fatalf("expected 400 for blocked loopback, got %d body=%s", rec.Code, rec.Body.String())
	}
	var errResp map[string]string
	_ = json.Unmarshal(rec.Body.Bytes(), &errResp)
	if !strings.Contains(errResp["error"], "127.0.0.1") {
		t.Fatalf("expected loopback error detail, got %v", errResp)
	}

	// 2. Explicit NOFX_LAN_ALLOWLIST allows 127.0.0.1:3425 and prefixed+short keys stay deterministic.
	t.Setenv("NOFX_LAN_ALLOWLIST", "127.0.0.1:3425")
	dupBody := `{
		"models": {
			"u1_custom": {"enabled": false, "api_key": "", "custom_api_url": "", "custom_model_name": ""},
			"custom": {"enabled": true, "api_key": "", "custom_api_url": "http://127.0.0.1:3425/v1", "custom_model_name": "group/nofx-decision"}
		}
	}`
	for attempt := 0; attempt < 10; attempt++ {
		req = httptest.NewRequest(http.MethodPut, "/api/models", strings.NewReader(dupBody))
		rec = httptest.NewRecorder()
		router.ServeHTTP(rec, req)
		if rec.Code != http.StatusOK {
			t.Fatalf("attempt %d: expected 200, got %d body=%s", attempt, rec.Code, rec.Body.String())
		}
		m, err := st.AIModel().Get(userID, userID+"_custom")
		if err != nil {
			t.Fatalf("Get updated custom model: %v", err)
		}
		if !m.Enabled || m.CustomAPIURL != "http://127.0.0.1:3425/v1" || m.CustomModelName != "group/nofx-decision" {
			t.Fatalf("attempt %d: short alias overwritten by prefixed key: %+v", attempt, m)
		}
	}
}

func TestGetTraderFromQueryFastPathSkipsLoadLock(t *testing.T) {
	gin.SetMode(gin.TestMode)
	st, err := store.New(filepath.Join(t.TempDir(), "fastpath.db"))
	if err != nil {
		t.Fatalf("store.New: %v", err)
	}
	t.Cleanup(func() { _ = st.Close() })

	const userID = "u-fast"
	if err := st.User().Create(&store.User{ID: userID, Email: "fast@test.com"}); err != nil {
		t.Fatalf("create user: %v", err)
	}
	exID, err := st.Exchange().Create(userID, "paper", "FastPaper", true,
		"", "", "", false, "", false, "", "", "", "", "", "", 0)
	if err != nil {
		t.Fatalf("create exchange: %v", err)
	}
	if err := st.AIModel().Create(userID, "u-fast_custom", "custom AI", "custom", true, "", "https://example.com/v1"); err != nil {
		t.Fatalf("create ai model: %v", err)
	}
	if err := st.Strategy().Create(&store.Strategy{ID: "strat-fast", UserID: userID, Name: "FastStrat", Config: `{}`}); err != nil {
		t.Fatalf("create strategy: %v", err)
	}
	const traderID = "trader-fast"
	if err := st.Trader().Create(&store.Trader{
		ID: traderID, UserID: userID, Name: "FastTrader",
		AIModelID: "u-fast_custom", ExchangeID: exID, StrategyID: "strat-fast", InitialBalance: 1000,
	}); err != nil {
		t.Fatalf("create trader: %v", err)
	}

	tm := manager.NewTraderManager()
	if err := tm.LoadUserTradersFromStore(st, userID); err != nil {
		t.Fatalf("LoadUserTradersFromStore: %v", err)
	}
	if _, err := tm.GetTrader(traderID); err != nil {
		t.Fatalf("GetTrader precheck: %v", err)
	}

	srv := &Server{store: st, traderManager: tm}
	r := gin.New()
	r.GET("/api/status", func(c *gin.Context) {
		c.Set("user_id", userID)
		srv.handleStatus(c)
	})

	// Hold tm.loadMu via an unrelated trader's RemoveTraderAndThen (simulating a
	// slow StopForRestart cycle in background).
	locked := make(chan struct{})
	release := make(chan struct{})
	done := make(chan struct{})
	go func() {
		defer close(done)
		_ = tm.RemoveTraderAndThen("other-trader", func() error {
			close(locked)
			<-release
			return nil
		})
	}()
	<-locked
	defer func() {
		close(release)
		<-done
	}()

	resCh := make(chan int, 1)
	go func() {
		req := httptest.NewRequest(http.MethodGet, "/api/status?trader_id="+traderID, nil)
		rec := httptest.NewRecorder()
		r.ServeHTTP(rec, req)
		resCh <- rec.Code
	}()

	select {
	case code := <-resCh:
		if code != http.StatusOK {
			t.Fatalf("expected 200 OK while loadMu held for another trader, got %d", code)
		}
	case <-time.After(500 * time.Millisecond):
		t.Fatal("GET /api/status stalled on tm.loadMu even though trader was already loaded")
	}
}

func TestHandleUpdateModelConfigsSkipsReloadForUnchangedModel(t *testing.T) {
	oldEnc := config.Get().TransportEncryption
	config.Get().TransportEncryption = false
	t.Cleanup(func() { config.Get().TransportEncryption = oldEnc })

	gin.SetMode(gin.TestMode)
	st, err := store.New(filepath.Join(t.TempDir(), "skipreload.db"))
	if err != nil {
		t.Fatalf("store.New: %v", err)
	}
	t.Cleanup(func() { _ = st.Close() })

	const userID = "u-skip"
	if err := st.User().Create(&store.User{ID: userID, Email: "skip@test.com"}); err != nil {
		t.Fatalf("create user: %v", err)
	}
	exID, err := st.Exchange().Create(userID, "paper", "SkipPaper", true,
		"", "", "", false, "", false, "", "", "", "", "", "", 0)
	if err != nil {
		t.Fatalf("create exchange: %v", err)
	}
	if err := st.AIModel().Create(userID, "u-skip_openai", "openai AI", "openai", true, "", "https://api.openai.com/v1"); err != nil {
		t.Fatalf("create openai: %v", err)
	}
	if err := st.AIModel().Create(userID, "u-skip_custom", "custom AI", "custom", false, "", ""); err != nil {
		t.Fatalf("create custom: %v", err)
	}
	if err := st.Strategy().Create(&store.Strategy{ID: "strat-skip", UserID: userID, Name: "SkipStrat", Config: `{}`}); err != nil {
		t.Fatalf("create strategy: %v", err)
	}
	const traderID = "trader-openai"
	if err := st.Trader().Create(&store.Trader{
		ID: traderID, UserID: userID, Name: "OpenAITrader",
		AIModelID: "u-skip_openai", ExchangeID: exID, StrategyID: "strat-skip", InitialBalance: 1000,
	}); err != nil {
		t.Fatalf("create trader: %v", err)
	}

	tm := manager.NewTraderManager()
	if err := tm.LoadUserTradersFromStore(st, userID); err != nil {
		t.Fatalf("LoadUserTradersFromStore: %v", err)
	}
	beforePtr, err := tm.GetTrader(traderID)
	if err != nil {
		t.Fatalf("GetTrader: %v", err)
	}

	srv := &Server{store: st, traderManager: tm}
	r := gin.New()
	r.PUT("/api/models", func(c *gin.Context) {
		c.Set("user_id", userID)
		srv.handleUpdateModelConfigs(c)
	})

	// Submit unchanged u-skip_openai alongside updated custom model.
	body := `{
		"models": {
			"u-skip_openai": {"enabled": true, "api_key": "", "custom_api_url": "https://api.openai.com/v1", "custom_model_name": ""},
			"custom": {"enabled": true, "api_key": "", "custom_api_url": "http://192.168.50.165:3425/v1", "custom_model_name": "m1"}
		}
	}`
	req := httptest.NewRequest(http.MethodPut, "/api/models", strings.NewReader(body))
	rec := httptest.NewRecorder()
	r.ServeHTTP(rec, req)
	if rec.Code != http.StatusOK {
		t.Fatalf("PUT /api/models: %d %s", rec.Code, rec.Body.String())
	}

	// Give any unintended background goroutine a brief window, then verify pointer identity stays intact.
	time.Sleep(50 * time.Millisecond)
	afterPtr, err := tm.GetTrader(traderID)
	if err != nil {
		t.Fatalf("trader evicted even though its model was unchanged: %v", err)
	}
	if afterPtr != beforePtr {
		t.Fatalf("trader instance was needlessly reloaded when only custom model changed")
	}
}
