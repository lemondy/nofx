package store

import (
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"strings"
	"sync"
	"time"

	"gorm.io/gorm"
)

const TelegramPushRetention = 7 * 24 * time.Hour

// TelegramPushRecord stores a delivered or failed Telegram push message (retained up to 7 days).
type TelegramPushRecord struct {
	ID        uint      `gorm:"primaryKey" json:"id"`
	Kind      string    `gorm:"size:24;index" json:"kind"`
	Title     string    `gorm:"size:256" json:"title"`
	Body      string    `gorm:"type:text" json:"body"`
	Status    string    `gorm:"size:16;index" json:"status"`
	Error     string    `gorm:"type:text" json:"error,omitempty"`
	CreatedAt time.Time `gorm:"index" json:"created_at"`
}

// TelegramConfig stores the Telegram bot binding (single row, always ID=1)
type TelegramConfig struct {
	BindCodeHash    string
	BindCodeExpires time.Time
	ID              uint      `gorm:"primaryKey"`
	BotToken        string    `gorm:"column:bot_token"`
	ChatID          int64     `gorm:"column:chat_id"`
	Username        string    `gorm:"column:username"` // @username for display
	BoundAt         time.Time `gorm:"column:bound_at"`
	ModelID         string    `gorm:"column:model_id;default:''"` // AI model used for Telegram replies
	Language        string    `gorm:"column:language;default:''"` // "zh" or "en"; empty = not chosen yet
	CreatedAt       time.Time
	UpdatedAt       time.Time
}

// String returns a safe string representation of TelegramConfig with the token masked.
func (tc TelegramConfig) String() string {
	token := "***"
	if tc.BotToken == "" {
		token = "<not set>"
	}
	return fmt.Sprintf("TelegramConfig{ID:%d, ChatID:%d, Username:%q, BotToken:%s, BoundAt:%v}",
		tc.ID, tc.ChatID, tc.Username, token, tc.BoundAt)
}

// TelegramConfigStore defines the interface for Telegram bot binding operations
type TelegramConfigStore interface {
	IssueBindCode() (string, error)
	BindWithCode(code string, chatID int64, username string) error
	Get() (*TelegramConfig, error)       // Get current config (may not exist)
	SaveToken(botToken string) error     // Save bot token only (Web UI sets this)
	Save(botToken, modelID string) error // Save bot token + selected AI model
	IsBound() (bool, error)              // Check if any user is bound
	GetBoundChatID() (int64, error)      // Get bound chat ID (0 if not bound)
	Unbind() error                       // Remove binding
	SetLanguage(lang string) error       // Set UI language ("en" or "zh")
	GetLanguage() string                 // Get UI language; returns "en" if not set
	RecordPush(kind, title, body, status, errMsg string) error
	ListPushHistory(days int, kind string, limit int) ([]TelegramPushRecord, error)
}

type telegramConfigStore struct {
	db *gorm.DB
	mu sync.RWMutex
}

// NewTelegramConfigStore creates a new TelegramConfigStore
func NewTelegramConfigStore(db *gorm.DB) TelegramConfigStore {
	return &telegramConfigStore{db: db}
}

func (s *telegramConfigStore) initTables() error {
	if err := s.db.AutoMigrate(&TelegramConfig{}, &TelegramPushRecord{}); err != nil {
		return err
	}
	cutoff := time.Now().Add(-TelegramPushRetention)
	return s.db.Where("created_at < ?", cutoff).Delete(&TelegramPushRecord{}).Error
}

func (s *telegramConfigStore) Get() (*TelegramConfig, error) {
	s.mu.RLock()
	defer s.mu.RUnlock()
	var cfg TelegramConfig
	if err := s.db.First(&cfg, 1).Error; err != nil {
		return nil, err
	}
	return &cfg, nil
}

func (s *telegramConfigStore) SaveToken(botToken string) error {
	return s.Save(botToken, "")
}

func (s *telegramConfigStore) Save(botToken, modelID string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	var cfg TelegramConfig
	result := s.db.First(&cfg, 1)
	if result.Error != nil && !errors.Is(result.Error, gorm.ErrRecordNotFound) {
		return result.Error
	}
	cfg.ID = 1
	cfg.BotToken = botToken
	cfg.ModelID = modelID
	return s.db.Save(&cfg).Error
}

func (s *telegramConfigStore) IsBound() (bool, error) {
	s.mu.RLock()
	defer s.mu.RUnlock()
	var cfg TelegramConfig
	if err := s.db.First(&cfg, 1).Error; err != nil {
		if errors.Is(err, gorm.ErrRecordNotFound) {
			return false, nil
		}
		return false, err
	}
	return cfg.ChatID != 0, nil
}

func (s *telegramConfigStore) GetBoundChatID() (int64, error) {
	s.mu.RLock()
	defer s.mu.RUnlock()
	var cfg TelegramConfig
	if err := s.db.First(&cfg, 1).Error; err != nil {
		if errors.Is(err, gorm.ErrRecordNotFound) {
			return 0, nil
		}
		return 0, err
	}
	return cfg.ChatID, nil
}

func (s *telegramConfigStore) Unbind() error {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.db.Model(&TelegramConfig{}).Where("id = 1").Updates(map[string]interface{}{
		"chat_id":           0,
		"username":          "",
		"bind_code_hash":    "",
		"bind_code_expires": time.Time{},
	}).Error
}

func (s *telegramConfigStore) SetLanguage(lang string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	var cfg TelegramConfig
	result := s.db.First(&cfg, 1)
	if result.Error != nil && !errors.Is(result.Error, gorm.ErrRecordNotFound) {
		return result.Error
	}
	cfg.ID = 1
	cfg.Language = lang
	return s.db.Save(&cfg).Error
}

func (s *telegramConfigStore) GetLanguage() string {
	s.mu.RLock()
	defer s.mu.RUnlock()
	var cfg TelegramConfig
	if err := s.db.First(&cfg, 1).Error; err != nil {
		return "en" // default: English
	}
	if cfg.Language == "" {
		return "en"
	}
	return cfg.Language
}

func (s *telegramConfigStore) IssueBindCode() (string, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	var cfg TelegramConfig
	if err := s.db.First(&cfg, 1).Error; err != nil {
		return "", err
	}
	if cfg.ChatID != 0 {
		return "", errors.New("already bound")
	}
	var bytes [16]byte
	if _, err := rand.Read(bytes[:]); err != nil {
		return "", err
	}
	code := hex.EncodeToString(bytes[:])
	hash := sha256.Sum256([]byte(code))
	err := s.db.Model(&TelegramConfig{}).Where("id = 1 AND chat_id = 0").Updates(map[string]interface{}{
		"bind_code_hash": hex.EncodeToString(hash[:]), "bind_code_expires": time.Now().Add(5 * time.Minute),
	}).Error
	return code, err
}

func (s *telegramConfigStore) BindWithCode(code string, chatID int64, username string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if code == "" || chatID == 0 {
		return errors.New("invalid binding code")
	}
	hash := sha256.Sum256([]byte(code))
	result := s.db.Model(&TelegramConfig{}).Where("id = 1 AND chat_id = 0 AND bind_code_hash = ? AND bind_code_expires > ?", hex.EncodeToString(hash[:]), time.Now()).Updates(map[string]interface{}{
		"chat_id": chatID, "username": username, "bound_at": time.Now(), "bind_code_hash": "", "bind_code_expires": time.Time{},
	})
	if result.Error != nil {
		return result.Error
	}
	if result.RowsAffected != 1 {
		return errors.New("binding code invalid, used or expired")
	}
	return nil
}

// RecordPush saves a Telegram push event and prunes records older than 7 days.
func (s *telegramConfigStore) RecordPush(kind, title, body, status, errMsg string) error {
	if s == nil || s.db == nil {
		return nil
	}
	s.mu.Lock()
	defer s.mu.Unlock()

	now := time.Now()
	rec := TelegramPushRecord{
		Kind:      strings.ToUpper(strings.TrimSpace(kind)),
		Title:     strings.TrimSpace(title),
		Body:      strings.TrimSpace(body),
		Status:    strings.TrimSpace(status),
		Error:     strings.TrimSpace(errMsg),
		CreatedAt: now,
	}
	if rec.Kind == "" {
		rec.Kind = "INFO"
	}
	if rec.Status == "" {
		rec.Status = "sent"
	}
	if err := s.db.Create(&rec).Error; err != nil {
		return err
	}
	cutoff := now.Add(-TelegramPushRetention)
	_ = s.db.Where("created_at < ?", cutoff).Delete(&TelegramPushRecord{}).Error
	return nil
}

// ListPushHistory returns Telegram push history clamped to at most the last 7 days, newest first.
func (s *telegramConfigStore) ListPushHistory(days int, kind string, limit int) ([]TelegramPushRecord, error) {
	if s == nil || s.db == nil {
		return []TelegramPushRecord{}, nil
	}
	if days <= 0 || days > 7 {
		days = 7
	}
	if limit <= 0 {
		limit = 50
	}
	if limit > 200 {
		limit = 200
	}

	now := time.Now()
	cutoff := now.Add(-TelegramPushRetention)
	since := now.Add(-time.Duration(days) * 24 * time.Hour)
	if since.Before(cutoff) {
		since = cutoff
	}

	s.mu.RLock()
	defer s.mu.RUnlock()

	q := s.db.Model(&TelegramPushRecord{}).Where("created_at >= ?", since)
	normKind := strings.ToLower(strings.TrimSpace(kind))
	switch normKind {
	case "", "all":
	case "news":
		q = q.Where("kind = ?", "NEWS")
	case "trading":
		q = q.Where("kind <> ?", "NEWS")
	default:
		q = q.Where("kind = ?", strings.ToUpper(normKind))
	}

	var rows []TelegramPushRecord
	if err := q.Order("created_at DESC, id DESC").Limit(limit).Find(&rows).Error; err != nil {
		return nil, err
	}
	return rows, nil
}
