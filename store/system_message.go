package store

import (
	"fmt"
	"strings"
	"time"

	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

const (
	MsgSeverityCritical = "critical"
	MsgSeverityError    = "error"
	MsgSeverityWarning  = "warning"
	MsgSeverityInfo     = "info"

	MsgCategoryDataAnomaly  = "data_anomaly"
	MsgCategoryTraderData   = "trader_data"
	MsgCategoryFunding      = "funding"
	MsgCategoryAICall       = "ai_call"
	MsgCategoryMarketSource = "market_source"
	MsgCategoryFactorMining = "factor_mining"
	MsgCategoryRiskHalt     = "risk_halt"
	MsgCategorySystem       = "system"

	MsgOriginRuntime    = "runtime"
	MsgOriginHealthScan = "health_scan"
	MsgOriginExplicit   = "explicit"
)

// SystemMessage stores deduplicated operational anomalies (data gaps, trader
// fetch failures, AI timeouts, funding errors, factor-mining staleness, etc.)
// surfaced in the Message Center bell & drawer.
type SystemMessage struct {
	ID              uint64 `gorm:"primaryKey;autoIncrement" json:"id"`
	DedupeKey       string `gorm:"type:text;not null;uniqueIndex:idx_sysmsg_dedupe" json:"dedupe_key"`
	UserID          string `gorm:"type:text;not null;default:'';index:idx_sysmsg_user" json:"user_id"`
	Category        string `gorm:"type:text;not null;default:'system';index:idx_sysmsg_cat" json:"category"`
	Severity        string `gorm:"type:text;not null;default:'warning';index:idx_sysmsg_sev" json:"severity"`
	Title           string `gorm:"type:text;not null" json:"title"`
	Message         string `gorm:"type:text;not null;default:''" json:"message"`
	Detail          string `gorm:"type:text;not null;default:''" json:"detail"`
	Source          string `gorm:"type:text;not null;default:''" json:"source"`
	TraderID        string `gorm:"type:text;not null;default:'';index:idx_sysmsg_trader" json:"trader_id"`
	TraderName      string `gorm:"type:text;not null;default:''" json:"trader_name"`
	Symbol          string `gorm:"type:text;not null;default:''" json:"symbol"`
	OccurrenceCount int    `gorm:"not null;default:1" json:"occurrence_count"`
	FirstSeenAt     int64  `gorm:"not null" json:"first_seen_at"`
	LastSeenAt      int64  `gorm:"not null;index:idx_sysmsg_last_seen" json:"last_seen_at"`
	IsRead          bool   `gorm:"not null;default:false;index:idx_sysmsg_read" json:"is_read"`
	Resolved        bool   `gorm:"not null;default:false;index:idx_sysmsg_resolved" json:"resolved"`
	ResolvedAt      int64  `gorm:"not null;default:0" json:"resolved_at"`
	Origin          string `gorm:"type:text;not null;default:'runtime'" json:"origin"`
}

func (SystemMessage) TableName() string { return "system_messages" }

type SystemMessageInput struct {
	DedupeKey  string
	UserID     string
	Category   string
	Severity   string
	Title      string
	Message    string
	Detail     string
	Source     string
	TraderID   string
	TraderName string
	Symbol     string
	Origin     string
	OccurredAt time.Time
}

type SystemMessageFilter struct {
	UserID   string
	Severity string
	Category string
	Status   string // "all" | "unread" | "active" | "resolved"
	TraderID string
	Search   string
	Limit    int
	Offset   int
}

type SystemMessageCounts struct {
	UnreadTotal    int64 `json:"unread_total"`
	UnreadAlert    int64 `json:"unread_alert"` // critical + error + warning
	UnreadCritical int64 `json:"unread_critical"`
	UnreadError    int64 `json:"unread_error"`
	UnreadWarning  int64 `json:"unread_warning"`
	UnreadInfo     int64 `json:"unread_info"`
	ActiveTotal    int64 `json:"active_total"`
}

type SystemMessageStore struct {
	db *gorm.DB
}

func NewSystemMessageStore(db *gorm.DB) *SystemMessageStore {
	return &SystemMessageStore{db: db}
}

func (s *SystemMessageStore) initTables() error {
	return s.db.AutoMigrate(&SystemMessage{})
}

func normalizeMsgSeverity(v string) string {
	switch strings.ToLower(strings.TrimSpace(v)) {
	case MsgSeverityCritical:
		return MsgSeverityCritical
	case MsgSeverityError:
		return MsgSeverityError
	case MsgSeverityInfo:
		return MsgSeverityInfo
	default:
		return MsgSeverityWarning
	}
}

func normalizeMsgCategory(v string) string {
	switch strings.ToLower(strings.TrimSpace(v)) {
	case MsgCategoryDataAnomaly,
		MsgCategoryTraderData,
		MsgCategoryFunding,
		MsgCategoryAICall,
		MsgCategoryMarketSource,
		MsgCategoryFactorMining,
		MsgCategoryRiskHalt,
		MsgCategorySystem:
		return strings.ToLower(strings.TrimSpace(v))
	default:
		return MsgCategorySystem
	}
}

func truncateMsgText(s string, maxLen int) string {
	r := []rune(strings.TrimSpace(s))
	if len(r) <= maxLen {
		return string(r)
	}
	return string(r[:maxLen]) + "…"
}

// Upsert inserts a new message or merges into the existing row with the same
// DedupeKey, incrementing occurrence_count and updating last_seen_at.
// If the existing row was previously resolved, it is re-opened as unread.
func (s *SystemMessageStore) Upsert(in SystemMessageInput) (*SystemMessage, error) {
	key := strings.TrimSpace(in.DedupeKey)
	if key == "" {
		return nil, fmt.Errorf("dedupe_key is required")
	}
	if len(key) > 240 {
		key = key[:240]
	}
	now := in.OccurredAt
	if now.IsZero() {
		now = time.Now().UTC()
	}
	ms := now.UTC().UnixMilli()
	origin := strings.TrimSpace(in.Origin)
	if origin == "" {
		origin = MsgOriginRuntime
	}
	msg := &SystemMessage{
		DedupeKey:       key,
		UserID:          strings.TrimSpace(in.UserID),
		Category:        normalizeMsgCategory(in.Category),
		Severity:        normalizeMsgSeverity(in.Severity),
		Title:           truncateMsgText(in.Title, 160),
		Message:         truncateMsgText(in.Message, 800),
		Detail:          truncateMsgText(in.Detail, 2000),
		Source:          truncateMsgText(in.Source, 160),
		TraderID:        strings.TrimSpace(in.TraderID),
		TraderName:      truncateMsgText(in.TraderName, 120),
		Symbol:          strings.ToUpper(strings.TrimSpace(in.Symbol)),
		OccurrenceCount: 1,
		FirstSeenAt:     ms,
		LastSeenAt:      ms,
		IsRead:          false,
		Resolved:        false,
		ResolvedAt:      0,
		Origin:          origin,
	}
	if msg.Title == "" {
		msg.Title = "系统异常"
	}

	err := s.db.Clauses(clause.OnConflict{
		Columns: []clause.Column{{Name: "dedupe_key"}},
		DoUpdates: clause.Assignments(map[string]interface{}{
			"occurrence_count": gorm.Expr("system_messages.occurrence_count + 1"),
			"last_seen_at":     gorm.Expr("CASE WHEN excluded.last_seen_at > system_messages.last_seen_at THEN excluded.last_seen_at ELSE system_messages.last_seen_at END"),
			"category":         gorm.Expr("excluded.category"),
			"severity":         gorm.Expr("excluded.severity"),
			"title":            gorm.Expr("excluded.title"),
			"message":          gorm.Expr("excluded.message"),
			"detail":           gorm.Expr("excluded.detail"),
			"source":           gorm.Expr("CASE WHEN excluded.source <> '' THEN excluded.source ELSE system_messages.source END"),
			"trader_id":        gorm.Expr("CASE WHEN excluded.trader_id <> '' THEN excluded.trader_id ELSE system_messages.trader_id END"),
			"trader_name":      gorm.Expr("CASE WHEN excluded.trader_name <> '' THEN excluded.trader_name ELSE system_messages.trader_name END"),
			"symbol":           gorm.Expr("CASE WHEN excluded.symbol <> '' THEN excluded.symbol ELSE system_messages.symbol END"),
			"user_id":          gorm.Expr("CASE WHEN excluded.user_id <> '' THEN excluded.user_id ELSE system_messages.user_id END"),
			"is_read":          gorm.Expr("CASE WHEN system_messages.resolved = ? THEN ? ELSE system_messages.is_read END", true, false),
			"resolved":         false,
			"resolved_at":      0,
			"origin":           gorm.Expr("excluded.origin"),
		}),
	}).Create(msg).Error
	if err != nil {
		return nil, err
	}
	var out SystemMessage
	if err := s.db.Where("dedupe_key = ?", key).First(&out).Error; err != nil {
		return msg, nil
	}
	return &out, nil
}

func (s *SystemMessageStore) scopedQuery(userID string) *gorm.DB {
	uid := strings.TrimSpace(userID)
	if uid == "" {
		return s.db.Model(&SystemMessage{}).Where("user_id = ''")
	}
	return s.db.Model(&SystemMessage{}).Where("user_id = '' OR user_id = ?", uid)
}

func (s *SystemMessageStore) List(f SystemMessageFilter) ([]SystemMessage, int64, error) {
	limit := f.Limit
	if limit <= 0 {
		limit = 50
	}
	if limit > 200 {
		limit = 200
	}
	offset := f.Offset
	if offset < 0 {
		offset = 0
	}

	q := s.scopedQuery(f.UserID)
	if sev := strings.ToLower(strings.TrimSpace(f.Severity)); sev != "" && sev != "all" {
		q = q.Where("severity = ?", sev)
	}
	if cat := strings.ToLower(strings.TrimSpace(f.Category)); cat != "" && cat != "all" {
		q = q.Where("category = ?", cat)
	}
	if tid := strings.TrimSpace(f.TraderID); tid != "" {
		q = q.Where("trader_id = ?", tid)
	}
	switch strings.ToLower(strings.TrimSpace(f.Status)) {
	case "unread":
		q = q.Where("is_read = ?", false).Where("resolved = ?", false)
	case "active":
		q = q.Where("resolved = ?", false)
	case "resolved":
		q = q.Where("resolved = ?", true)
	}
	if search := strings.TrimSpace(f.Search); search != "" {
		like := "%" + strings.ToLower(search) + "%"
		q = q.Where(
			"LOWER(title) LIKE ? OR LOWER(message) LIKE ? OR LOWER(detail) LIKE ? OR LOWER(symbol) LIKE ? OR LOWER(trader_name) LIKE ? OR LOWER(source) LIKE ?",
			like, like, like, like, like, like,
		)
	}

	var total int64
	if err := q.Count(&total).Error; err != nil {
		return nil, 0, err
	}

	var items []SystemMessage
	err := q.Order("resolved ASC, last_seen_at DESC, id DESC").Limit(limit).Offset(offset).Find(&items).Error
	if err != nil {
		return nil, 0, err
	}
	return items, total, nil
}

func (s *SystemMessageStore) Counts(userID string) (SystemMessageCounts, error) {
	var counts SystemMessageCounts
	type row struct {
		Severity string
		Cnt      int64
	}
	var unreadRows []row
	if err := s.scopedQuery(userID).
		Select("severity, COUNT(*) AS cnt").
		Where("is_read = ?", false).
		Where("resolved = ?", false).
		Group("severity").
		Scan(&unreadRows).Error; err != nil {
		return counts, err
	}
	for _, r := range unreadRows {
		counts.UnreadTotal += r.Cnt
		switch r.Severity {
		case MsgSeverityCritical:
			counts.UnreadCritical += r.Cnt
			counts.UnreadAlert += r.Cnt
		case MsgSeverityError:
			counts.UnreadError += r.Cnt
			counts.UnreadAlert += r.Cnt
		case MsgSeverityWarning:
			counts.UnreadWarning += r.Cnt
			counts.UnreadAlert += r.Cnt
		case MsgSeverityInfo:
			counts.UnreadInfo += r.Cnt
		}
	}
	if err := s.scopedQuery(userID).Where("resolved = ?", false).Count(&counts.ActiveTotal).Error; err != nil {
		return counts, err
	}
	return counts, nil
}

func (s *SystemMessageStore) MarkRead(userID string, id uint64) (bool, error) {
	res := s.scopedQuery(userID).Where("id = ?", id).Update("is_read", true)
	return res.RowsAffected > 0, res.Error
}

func (s *SystemMessageStore) MarkAllRead(userID, category, severity string) (int64, error) {
	q := s.scopedQuery(userID).Where("is_read = ?", false)
	if cat := strings.ToLower(strings.TrimSpace(category)); cat != "" && cat != "all" {
		q = q.Where("category = ?", cat)
	}
	if sev := strings.ToLower(strings.TrimSpace(severity)); sev != "" && sev != "all" {
		q = q.Where("severity = ?", sev)
	}
	res := q.Update("is_read", true)
	return res.RowsAffected, res.Error
}

func (s *SystemMessageStore) SetResolved(userID string, id uint64, resolved bool) (bool, error) {
	updates := map[string]interface{}{
		"resolved": resolved,
	}
	if resolved {
		updates["resolved_at"] = time.Now().UTC().UnixMilli()
		updates["is_read"] = true
	} else {
		updates["resolved_at"] = 0
	}
	res := s.scopedQuery(userID).Where("id = ?", id).Updates(updates)
	return res.RowsAffected > 0, res.Error
}

// AutoResolveMissingKeys resolves active health_scan messages whose dedupe_key
// starts with prefix and is absent from activeKeys.
func (s *SystemMessageStore) AutoResolveMissingKeys(prefix string, activeKeys map[string]struct{}, now time.Time) (int64, error) {
	var rows []struct {
		ID        uint64
		DedupeKey string
	}
	if err := s.db.Model(&SystemMessage{}).
		Select("id, dedupe_key").
		Where("origin = ? AND resolved = ? AND dedupe_key LIKE ?", MsgOriginHealthScan, false, prefix+"%").
		Scan(&rows).Error; err != nil {
		return 0, err
	}
	var resolveIDs []uint64
	for _, r := range rows {
		if _, ok := activeKeys[r.DedupeKey]; !ok {
			resolveIDs = append(resolveIDs, r.ID)
		}
	}
	if len(resolveIDs) == 0 {
		return 0, nil
	}
	res := s.db.Model(&SystemMessage{}).
		Where("id IN ?", resolveIDs).
		Updates(map[string]interface{}{
			"resolved":    true,
			"resolved_at": now.UTC().UnixMilli(),
			"is_read":     true,
		})
	return res.RowsAffected, res.Error
}

// DeleteResolved removes resolved messages visible to userID. When maxAgeDays > 0,
// only messages resolved before now-maxAgeDays are removed.
func (s *SystemMessageStore) DeleteResolved(userID string, maxAgeDays int) (int64, error) {
	q := s.scopedQuery(userID).Where("resolved = ?", true)
	if maxAgeDays > 0 {
		cutoff := time.Now().UTC().AddDate(0, 0, -maxAgeDays).UnixMilli()
		q = q.Where("resolved_at > 0 AND resolved_at < ?", cutoff)
	}
	res := q.Delete(&SystemMessage{})
	return res.RowsAffected, res.Error
}

// Prune bounds total table size and removes very old resolved records.
func (s *SystemMessageStore) Prune(maxRows, maxAgeDays int) error {
	if maxAgeDays > 0 {
		cutoff := time.Now().UTC().AddDate(0, 0, -maxAgeDays).UnixMilli()
		if err := s.db.Where("resolved = ? AND resolved_at > 0 AND resolved_at < ?", true, cutoff).Delete(&SystemMessage{}).Error; err != nil {
			return err
		}
	}
	if maxRows <= 0 {
		return nil
	}
	var total int64
	if err := s.db.Model(&SystemMessage{}).Count(&total).Error; err != nil || total <= int64(maxRows) {
		return err
	}
	excess := int(total) - maxRows
	var ids []uint64
	if err := s.db.Model(&SystemMessage{}).
		Select("id").
		Order("resolved DESC, last_seen_at ASC, id ASC").
		Limit(excess).
		Pluck("id", &ids).Error; err != nil || len(ids) == 0 {
		return err
	}
	return s.db.Where("id IN ?", ids).Delete(&SystemMessage{}).Error
}
