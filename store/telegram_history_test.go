package store

import (
	"path/filepath"
	"testing"
	"time"
)

func TestTelegramPushHistoryRetentionAndFilter(t *testing.T) {
	st, err := New(filepath.Join(t.TempDir(), "test.db"))
	if err != nil {
		t.Fatalf("New store failed: %v", err)
	}
	defer st.Close()

	tc := st.TelegramConfig().(*telegramConfigStore)

	// Insert an 8-day-old record directly; RecordPush must prune it and ListPushHistory must clamp to 7 days.
	stale := TelegramPushRecord{
		Kind:      "NEWS",
		Title:     "old-news",
		Body:      "too old",
		Status:    "sent",
		CreatedAt: time.Now().Add(-8 * 24 * time.Hour),
	}
	if err := tc.db.Create(&stale).Error; err != nil {
		t.Fatalf("seed stale record: %v", err)
	}

	if err := tc.RecordPush("news", "方程式新闻", "最新快讯正文", "sent", ""); err != nil {
		t.Fatalf("RecordPush news: %v", err)
	}
	if err := tc.RecordPush("order", "mac-nofx", "开多 BTCUSDT", "sent", ""); err != nil {
		t.Fatalf("RecordPush order: %v", err)
	}

	// Asking for 30 days must still clamp to at most 7 days.
	all, err := tc.ListPushHistory(30, "all", 50)
	if err != nil {
		t.Fatalf("ListPushHistory all: %v", err)
	}
	if len(all) != 2 {
		t.Fatalf("expected 2 records within 7 days, got %d (%+v)", len(all), all)
	}
	if all[0].Kind != "ORDER" || all[1].Kind != "NEWS" {
		t.Fatalf("expected newest first ORDER then NEWS, got %+v", all)
	}

	newsOnly, err := tc.ListPushHistory(7, "news", 50)
	if err != nil {
		t.Fatalf("ListPushHistory news: %v", err)
	}
	if len(newsOnly) != 1 || newsOnly[0].Title != "方程式新闻" {
		t.Fatalf("expected 1 news record, got %+v", newsOnly)
	}

	tradingOnly, err := tc.ListPushHistory(7, "trading", 50)
	if err != nil {
		t.Fatalf("ListPushHistory trading: %v", err)
	}
	if len(tradingOnly) != 1 || tradingOnly[0].Kind != "ORDER" {
		t.Fatalf("expected 1 trading record, got %+v", tradingOnly)
	}
}
