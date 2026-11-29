package api

import (
	"net/http"
	"os"
	"path/filepath"
	"strings"

	"nofx/logger"

	"github.com/gin-gonic/gin"
)

func resolveWebDistDir() string {
	candidates := []string{}
	if env := strings.TrimSpace(os.Getenv("NOFX_WEB_DIST")); env != "" {
		candidates = append(candidates, env)
	}
	candidates = append(candidates, filepath.Join("web", "dist"))
	if exe, err := os.Executable(); err == nil {
		candidates = append(candidates, filepath.Join(filepath.Dir(exe), "web", "dist"))
	}
	for _, dir := range candidates {
		abs, err := filepath.Abs(dir)
		if err != nil {
			continue
		}
		if info, err := os.Stat(filepath.Join(abs, "index.html")); err == nil && !info.IsDir() {
			return abs
		}
	}
	return ""
}

// registerWebUI mounts static asset and SPA fallback serving when a built
// frontend bundle (web/dist/index.html) is present. /api/* routes always stay API-only.
func (s *Server) registerWebUI() {
	distDir := resolveWebDistDir()
	if distDir == "" {
		return
	}
	s.registerWebUIDir(distDir)
	logger.Infof("🖥️ Serving built Web UI from %s", distDir)
}

func (s *Server) registerWebUIDir(distDir string) {
	indexPath := filepath.Join(distDir, "index.html")
	s.router.NoRoute(func(c *gin.Context) {
		reqPath := c.Request.URL.Path
		if reqPath == "/api" || strings.HasPrefix(reqPath, "/api/") {
			c.JSON(http.StatusNotFound, gin.H{"error": "endpoint not found"})
			return
		}
		if c.Request.Method != http.MethodGet && c.Request.Method != http.MethodHead {
			c.Status(http.StatusNotFound)
			return
		}

		cleanRel := strings.TrimPrefix(filepath.Clean("/"+reqPath), "/")
		if cleanRel != "" && cleanRel != "." {
			target := filepath.Join(distDir, filepath.FromSlash(cleanRel))
			if rel, err := filepath.Rel(distDir, target); err == nil && rel != ".." && !strings.HasPrefix(rel, ".."+string(filepath.Separator)) {
				if info, err := os.Stat(target); err == nil && !info.IsDir() {
					if strings.HasPrefix(cleanRel, "assets/") {
						c.Header("Cache-Control", "public, max-age=31536000, immutable")
					}
					c.File(target)
					return
				}
			}
		}

		c.Header("Cache-Control", "no-cache")
		c.File(indexPath)
	})
}
