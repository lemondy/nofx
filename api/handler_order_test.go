package api

import (
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/gin-gonic/gin"
	"gorm.io/gorm"
	"nofx/manager"
	"nofx/store"
)

func TestHandleHealthReturnsRFC3339Time(t *testing.T) {
	gin.SetMode(gin.TestMode)
	s := &Server{}
	r := gin.New()
	r.GET("/api/health", s.handleHealth)

	w := httptest.NewRecorder()
	r.ServeHTTP(w, httptest.NewRequest(http.MethodGet, "/api/health", nil))
	if w.Code != http.StatusOK {
		t.Fatalf("status=%d body=%s", w.Code, w.Body.String())
	}
	var resp struct {
		Status string `json:"status"`
		Time   string `json:"time"`
	}
	if err := json.Unmarshal(w.Body.Bytes(), &resp); err != nil {
		t.Fatalf("decode: %v", err)
	}
	if resp.Status != "ok" || resp.Time == "" {
		t.Fatalf("unexpected health response: %s", w.Body.String())
	}
	if _, err := time.Parse(time.RFC3339, resp.Time); err != nil {
		t.Fatalf("time %q is not RFC3339: %v", resp.Time, err)
	}
}

func TestCORSMiddlewareAllowlist(t *testing.T) {
	gin.SetMode(gin.TestMode)

	t.Setenv("CORS_ALLOWED_ORIGINS", "")
	rDefault := gin.New()
	rDefault.Use(corsMiddleware())
	rDefault.GET("/ok", func(c *gin.Context) { c.Status(http.StatusOK) })
	wDefault := httptest.NewRecorder()
	reqDefault := httptest.NewRequest(http.MethodGet, "/ok", nil)
	reqDefault.Header.Set("Origin", "http://localhost:3000")
	rDefault.ServeHTTP(wDefault, reqDefault)
	if got := wDefault.Header().Get("Access-Control-Allow-Origin"); got != "*" {
		t.Fatalf("default CORS header=%q, want *", got)
	}

	t.Setenv("CORS_ALLOWED_ORIGINS", "https://app.example.com, http://127.0.0.1:3000")
	rAllow := gin.New()
	rAllow.Use(corsMiddleware())
	rAllow.GET("/ok", func(c *gin.Context) { c.Status(http.StatusOK) })

	wAllowed := httptest.NewRecorder()
	reqAllowed := httptest.NewRequest(http.MethodGet, "/ok", nil)
	reqAllowed.Header.Set("Origin", "http://127.0.0.1:3000")
	rAllow.ServeHTTP(wAllowed, reqAllowed)
	if got := wAllowed.Header().Get("Access-Control-Allow-Origin"); got != "http://127.0.0.1:3000" {
		t.Fatalf("allowed origin CORS header=%q", got)
	}
	if got := wAllowed.Header().Get("Vary"); got != "Origin" {
		t.Fatalf("allowed origin Vary=%q, want Origin", got)
	}

	wDenied := httptest.NewRecorder()
	reqDenied := httptest.NewRequest(http.MethodGet, "/ok", nil)
	reqDenied.Header.Set("Origin", "https://evil.example")
	rAllow.ServeHTTP(wDenied, reqDenied)
	if got := wDenied.Header().Get("Access-Control-Allow-Origin"); got != "" {
		t.Fatalf("denied origin CORS header=%q, want empty", got)
	}
}

func TestRouteRegistryDeduplicates(t *testing.T) {
	routeRegistryMu.Lock()
	old := append([]RouteDoc(nil), routeRegistry...)
	routeRegistry = nil
	routeRegistryMu.Unlock()
	t.Cleanup(func() {
		routeRegistryMu.Lock()
		routeRegistry = old
		routeRegistryMu.Unlock()
	})

	s := &Server{}
	g1 := gin.New().Group("/api")
	g2 := gin.New().Group("/api")
	s.route(g1, "GET", "/dedupe-test", "first desc", func(c *gin.Context) {})
	s.route(g2, "GET", "/dedupe-test", "updated desc", func(c *gin.Context) {})

	routeRegistryMu.Lock()
	count := len(routeRegistry)
	routeRegistryMu.Unlock()
	if count != 1 {
		t.Fatalf("expected 1 deduplicated route, got %d", count)
	}
	docs := GetAPIDocs()
	if !strings.Contains(docs, "updated desc") || strings.Contains(docs, "first desc") {
		t.Fatalf("expected updated route doc, got:\n%s", docs)
	}
}

func TestHandlePositionHistoryPartialClosesError(t *testing.T) {
	gin.SetMode(gin.TestMode)
	st, err := store.New(filepath.Join(t.TempDir(), "history.db"))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = st.Close() })

	const userID = "user-hist"
	if err := st.User().Create(&store.User{ID: userID, Email: "hist@test.com"}); err != nil {
		t.Fatal(err)
	}
	exID, err := st.Exchange().Create(userID, "paper", "HistPaper", true,
		"", "", "", false, "", false, "", "", "", "", "", "", 0)
	if err != nil {
		t.Fatal(err)
	}
	if err := st.AIModel().Create(userID, "user-hist_custom", "custom AI", "custom", true, "", "https://example.com/v1"); err != nil {
		t.Fatal(err)
	}
	if err := st.Strategy().Create(&store.Strategy{ID: "strat-hist", UserID: userID, Name: "HistStrat", Config: `{}`}); err != nil {
		t.Fatal(err)
	}
	const traderID = "trader-hist"
	if err := st.Trader().Create(&store.Trader{
		ID: traderID, UserID: userID, Name: "HistTrader",
		AIModelID: "user-hist_custom", ExchangeID: exID, StrategyID: "strat-hist", InitialBalance: 1000,
	}); err != nil {
		t.Fatal(err)
	}

	tm := manager.NewTraderManager()
	if err := tm.LoadUserTradersFromStore(st, userID); err != nil {
		t.Fatal(err)
	}
	srv := &Server{store: st, traderManager: tm}

	db := st.GormDB()
	const cb = "test_partial_closes_failure"
	var posQueries int
	if err := db.Callback().Query().Before("gorm:query").Register(cb, func(q *gorm.DB) {
		if q.Statement.Table == "trader_positions" {
			posQueries++
			if posQueries == 2 {
				q.AddError(errors.New("injected partial closes failure"))
			}
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Callback().Query().Remove(cb) })

	r := gin.New()
	r.GET("/api/positions/history", func(c *gin.Context) {
		c.Set("user_id", userID)
		srv.handlePositionHistory(c)
	})
	w := httptest.NewRecorder()
	r.ServeHTTP(w, httptest.NewRequest(http.MethodGet, "/api/positions/history?trader_id="+traderID, nil))
	if w.Code != http.StatusOK {
		t.Fatalf("status=%d body=%s", w.Code, w.Body.String())
	}
	var resp map[string]interface{}
	if err := json.Unmarshal(w.Body.Bytes(), &resp); err != nil {
		t.Fatalf("decode: %v", err)
	}
	got, _ := resp["partial_closes_error"].(string)
	if !strings.Contains(got, "injected partial closes failure") {
		t.Fatalf("expected partial_closes_error, got %v (body=%s)", resp["partial_closes_error"], w.Body.String())
	}
}
