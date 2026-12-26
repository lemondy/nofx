package api

import (
	"bytes"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"strconv"
	"testing"

	"nofx/store"

	"github.com/gin-gonic/gin"
)

func newTestMessagesServer(t *testing.T) (*Server, *store.Store) {
	t.Helper()
	gin.SetMode(gin.TestMode)
	st, err := store.New(filepath.Join(t.TempDir(), "api_msgs.db"))
	if err != nil {
		t.Fatalf("open store: %v", err)
	}
	t.Cleanup(func() { _ = st.Close() })
	s := &Server{store: st}
	r := gin.New()
	authMW := func(c *gin.Context) {
		if uid := c.GetHeader("X-User-ID"); uid != "" {
			c.Set("user_id", uid)
		}
		c.Next()
	}
	g := r.Group("/api", authMW)
	g.GET("/messages", s.handleListMessages)
	g.GET("/messages/summary", s.handleMessagesSummary)
	g.POST("/messages/read-all", s.handleMarkAllMessagesRead)
	g.POST("/messages/scan", s.handleScanMessages)
	g.POST("/messages/:id/read", s.handleMarkMessageRead)
	g.POST("/messages/:id/resolve", s.handleResolveMessage)
	g.DELETE("/messages/resolved", s.handleDeleteResolvedMessages)
	s.router = r
	return s, st
}

func TestMessagesAPIAuthAndLifecycle(t *testing.T) {
	s, st := newTestMessagesServer(t)

	// Missing auth -> 401
	w := httptest.NewRecorder()
	s.router.ServeHTTP(w, httptest.NewRequest(http.MethodGet, "/api/messages", nil))
	if w.Code != http.StatusUnauthorized {
		t.Fatalf("want 401, got %d", w.Code)
	}

	m1, _ := st.SystemMessage().Upsert(store.SystemMessageInput{
		DedupeKey: "k1", UserID: "u1", Category: store.MsgCategoryFunding,
		Severity: store.MsgSeverityError, Title: "Funding 403", Message: "COINUSDT 403", Symbol: "COINUSDT",
	})
	_, _ = st.SystemMessage().Upsert(store.SystemMessageInput{
		DedupeKey: "k2", UserID: "u2", Category: store.MsgCategoryAICall,
		Severity: store.MsgSeverityError, Title: "Other user AI error",
	})

	req := httptest.NewRequest(http.MethodGet, "/api/messages?category=funding", nil)
	req.Header.Set("X-User-ID", "u1")
	w = httptest.NewRecorder()
	s.router.ServeHTTP(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("list code=%d body=%s", w.Code, w.Body.String())
	}
	var listResp struct {
		Total  int64                     `json:"total"`
		Counts store.SystemMessageCounts `json:"counts"`
	}
	if err := json.Unmarshal(w.Body.Bytes(), &listResp); err != nil {
		t.Fatal(err)
	}
	if listResp.Total != 1 || listResp.Counts.UnreadAlert != 1 {
		t.Fatalf("unexpected listResp: %+v", listResp)
	}

	// Mark read
	idStr := strconv.FormatUint(m1.ID, 10)
	req = httptest.NewRequest(http.MethodPost, "/api/messages/"+idStr+"/read", nil)
	req.Header.Set("X-User-ID", "u1")
	w = httptest.NewRecorder()
	s.router.ServeHTTP(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("mark read code=%d body=%s", w.Code, w.Body.String())
	}

	// Resolve + delete resolved
	req = httptest.NewRequest(http.MethodPost, "/api/messages/"+idStr+"/resolve", bytes.NewBufferString(`{"resolved":true}`))
	req.Header.Set("X-User-ID", "u1")
	req.Header.Set("Content-Type", "application/json")
	w = httptest.NewRecorder()
	s.router.ServeHTTP(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("resolve code=%d body=%s", w.Code, w.Body.String())
	}

	req = httptest.NewRequest(http.MethodDelete, "/api/messages/resolved", nil)
	req.Header.Set("X-User-ID", "u1")
	w = httptest.NewRecorder()
	s.router.ServeHTTP(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("delete code=%d body=%s", w.Code, w.Body.String())
	}
	var delResp struct {
		Deleted int64 `json:"deleted"`
	}
	_ = json.Unmarshal(w.Body.Bytes(), &delResp)
	if delResp.Deleted != 1 {
		t.Fatalf("expected deleted=1, got %+v", delResp)
	}
}
