package api

import (
	"context"
	"net/http"
	"nofx/msgcenter"
	"nofx/store"
	"strconv"
	"time"

	"github.com/gin-gonic/gin"
)

// SetMessageCenter attaches the background Message Center service so the API
// can report last scan time and trigger on-demand health scans.
func (s *Server) SetMessageCenter(svc *msgcenter.Service) {
	s.msgCenter = svc
}

func (s *Server) lastMsgScanAt() string {
	if s.msgCenter == nil {
		return ""
	}
	t := s.msgCenter.LastScanAt()
	if t.IsZero() {
		return ""
	}
	return t.UTC().Format(time.RFC3339)
}

func (s *Server) handleListMessages(c *gin.Context) {
	userID := c.GetString("user_id")
	if userID == "" {
		c.JSON(http.StatusUnauthorized, gin.H{"error": "Unauthorized"})
		return
	}
	limit := 50
	if v := c.Query("limit"); v != "" {
		if parsed, err := strconv.Atoi(v); err == nil {
			limit = parsed
		}
	}
	offset := 0
	if v := c.Query("offset"); v != "" {
		if parsed, err := strconv.Atoi(v); err == nil {
			offset = parsed
		}
	}
	filter := store.SystemMessageFilter{
		UserID:   userID,
		Severity: c.Query("severity"),
		Category: c.Query("category"),
		Status:   c.Query("status"),
		TraderID: c.Query("trader_id"),
		Search:   c.Query("q"),
		Limit:    limit,
		Offset:   offset,
	}
	items, total, err := s.store.SystemMessage().List(filter)
	if err != nil {
		SafeInternalError(c, "list system messages", err)
		return
	}
	counts, err := s.store.SystemMessage().Counts(userID)
	if err != nil {
		SafeInternalError(c, "count system messages", err)
		return
	}
	c.JSON(http.StatusOK, gin.H{
		"items":        items,
		"total":        total,
		"counts":       counts,
		"last_scan_at": s.lastMsgScanAt(),
	})
}

func (s *Server) handleMessagesSummary(c *gin.Context) {
	userID := c.GetString("user_id")
	if userID == "" {
		c.JSON(http.StatusUnauthorized, gin.H{"error": "Unauthorized"})
		return
	}
	counts, err := s.store.SystemMessage().Counts(userID)
	if err != nil {
		SafeInternalError(c, "count system messages", err)
		return
	}
	c.JSON(http.StatusOK, gin.H{
		"counts":       counts,
		"last_scan_at": s.lastMsgScanAt(),
	})
}

func (s *Server) handleMarkMessageRead(c *gin.Context) {
	userID := c.GetString("user_id")
	if userID == "" {
		c.JSON(http.StatusUnauthorized, gin.H{"error": "Unauthorized"})
		return
	}
	id, err := strconv.ParseUint(c.Param("id"), 10, 64)
	if err != nil || id == 0 {
		SafeBadRequest(c, "invalid message id")
		return
	}
	updated, err := s.store.SystemMessage().MarkRead(userID, id)
	if err != nil {
		SafeInternalError(c, "mark message read", err)
		return
	}
	if !updated {
		c.JSON(http.StatusNotFound, gin.H{"error": "message not found"})
		return
	}
	counts, _ := s.store.SystemMessage().Counts(userID)
	c.JSON(http.StatusOK, gin.H{"ok": true, "counts": counts})
}

func (s *Server) handleMarkAllMessagesRead(c *gin.Context) {
	userID := c.GetString("user_id")
	if userID == "" {
		c.JSON(http.StatusUnauthorized, gin.H{"error": "Unauthorized"})
		return
	}
	var body struct {
		Category string `json:"category"`
		Severity string `json:"severity"`
	}
	_ = c.ShouldBindJSON(&body)
	affected, err := s.store.SystemMessage().MarkAllRead(userID, body.Category, body.Severity)
	if err != nil {
		SafeInternalError(c, "mark all messages read", err)
		return
	}
	counts, _ := s.store.SystemMessage().Counts(userID)
	c.JSON(http.StatusOK, gin.H{"ok": true, "updated": affected, "counts": counts})
}

func (s *Server) handleResolveMessage(c *gin.Context) {
	userID := c.GetString("user_id")
	if userID == "" {
		c.JSON(http.StatusUnauthorized, gin.H{"error": "Unauthorized"})
		return
	}
	id, err := strconv.ParseUint(c.Param("id"), 10, 64)
	if err != nil || id == 0 {
		SafeBadRequest(c, "invalid message id")
		return
	}
	body := struct {
		Resolved *bool `json:"resolved"`
	}{}
	_ = c.ShouldBindJSON(&body)
	resolved := true
	if body.Resolved != nil {
		resolved = *body.Resolved
	}
	updated, err := s.store.SystemMessage().SetResolved(userID, id, resolved)
	if err != nil {
		SafeInternalError(c, "resolve message", err)
		return
	}
	if !updated {
		c.JSON(http.StatusNotFound, gin.H{"error": "message not found"})
		return
	}
	counts, _ := s.store.SystemMessage().Counts(userID)
	c.JSON(http.StatusOK, gin.H{"ok": true, "resolved": resolved, "counts": counts})
}

func (s *Server) handleScanMessages(c *gin.Context) {
	userID := c.GetString("user_id")
	if userID == "" {
		c.JSON(http.StatusUnauthorized, gin.H{"error": "Unauthorized"})
		return
	}
	var scannedAt time.Time
	var emitted int
	if s.msgCenter != nil {
		ctx, cancel := context.WithTimeout(c.Request.Context(), 15*time.Second)
		defer cancel()
		var err error
		scannedAt, emitted, err = s.msgCenter.ScanNow(ctx, false)
		if err != nil {
			SafeInternalError(c, "scan system messages", err)
			return
		}
	}
	counts, err := s.store.SystemMessage().Counts(userID)
	if err != nil {
		SafeInternalError(c, "count system messages", err)
		return
	}
	lastScan := ""
	if !scannedAt.IsZero() {
		lastScan = scannedAt.UTC().Format(time.RFC3339)
	}
	c.JSON(http.StatusOK, gin.H{
		"ok":           true,
		"emitted":      emitted,
		"last_scan_at": lastScan,
		"counts":       counts,
	})
}

func (s *Server) handleDeleteResolvedMessages(c *gin.Context) {
	userID := c.GetString("user_id")
	if userID == "" {
		c.JSON(http.StatusUnauthorized, gin.H{"error": "Unauthorized"})
		return
	}
	days := 0
	if v := c.Query("older_than_days"); v != "" {
		if parsed, err := strconv.Atoi(v); err == nil && parsed > 0 {
			days = parsed
		}
	}
	deleted, err := s.store.SystemMessage().DeleteResolved(userID, days)
	if err != nil {
		SafeInternalError(c, "delete resolved messages", err)
		return
	}
	counts, _ := s.store.SystemMessage().Counts(userID)
	c.JSON(http.StatusOK, gin.H{"ok": true, "deleted": deleted, "counts": counts})
}
