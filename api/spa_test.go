package api

import (
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/gin-gonic/gin"
)

func TestWebUISPAFallbackAndAPIIsolation(t *testing.T) {
	gin.SetMode(gin.TestMode)
	dir := t.TempDir()
	if err := os.MkdirAll(filepath.Join(dir, "assets"), 0755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "index.html"), []byte("<!doctype html><html>NOFX-SPA</html>"), 0644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "assets", "app.js"), []byte("console.log('ok')"), 0644); err != nil {
		t.Fatal(err)
	}

	s := &Server{router: gin.New()}
	s.router.GET("/api/health", s.handleHealth)
	s.registerWebUIDir(dir)

	// 1. Existing API route stays JSON.
	w := httptest.NewRecorder()
	req := httptest.NewRequest(http.MethodGet, "/api/health", nil)
	s.router.ServeHTTP(w, req)
	if w.Code != http.StatusOK || !strings.Contains(w.Body.String(), `"ok"`) {
		t.Fatalf("/api/health failed: code=%d body=%s", w.Code, w.Body.String())
	}

	// 2. Missing API route returns 404 JSON, never index.html.
	w = httptest.NewRecorder()
	req = httptest.NewRequest(http.MethodGet, "/api/does-not-exist", nil)
	s.router.ServeHTTP(w, req)
	if w.Code != http.StatusNotFound || strings.Contains(w.Body.String(), "NOFX-SPA") {
		t.Fatalf("missing API leaked SPA: code=%d body=%s", w.Code, w.Body.String())
	}

	// 3. Asset file serves directly with immutable cache header.
	w = httptest.NewRecorder()
	req = httptest.NewRequest(http.MethodGet, "/assets/app.js", nil)
	s.router.ServeHTTP(w, req)
	if w.Code != http.StatusOK || !strings.Contains(w.Body.String(), "console.log") || !strings.Contains(w.Header().Get("Cache-Control"), "immutable") {
		t.Fatalf("asset failed: code=%d cc=%q body=%s", w.Code, w.Header().Get("Cache-Control"), w.Body.String())
	}

	// 4. Client route falls back to index.html.
	w = httptest.NewRecorder()
	req = httptest.NewRequest(http.MethodGet, "/traders/settings", nil)
	s.router.ServeHTTP(w, req)
	if w.Code != http.StatusOK || !strings.Contains(w.Body.String(), "NOFX-SPA") {
		t.Fatalf("SPA fallback failed: code=%d body=%s", w.Code, w.Body.String())
	}
}
