package store

import (
	"path/filepath"
	"testing"
	"time"
)

func newTestMessageStore(t *testing.T) *Store {
	t.Helper()
	st, err := New(filepath.Join(t.TempDir(), "messages.db"))
	if err != nil {
		t.Fatalf("open store: %v", err)
	}
	t.Cleanup(func() { _ = st.Close() })
	return st
}

func TestSystemMessageUpsertDedupeAndReopen(t *testing.T) {
	st := newTestMessageStore(t)
	ms := st.SystemMessage()
	t0 := time.Date(2026, 12, 26, 2, 0, 0, 0, time.UTC)

	first, err := ms.Upsert(SystemMessageInput{
		DedupeKey:  "runtime:funding:403:COINBUSDT",
		UserID:     "u1",
		Category:   MsgCategoryFunding,
		Severity:   MsgSeverityError,
		Title:      "资金费率拉取失败 (403)：COINBUSDT",
		Message:    "first",
		Symbol:     "coinbusdt",
		OccurredAt: t0,
	})
	if err != nil {
		t.Fatalf("upsert 1: %v", err)
	}
	if first.OccurrenceCount != 1 || first.Symbol != "COINBUSDT" {
		t.Fatalf("unexpected first: %+v", first)
	}

	// Mark read, then emit duplicate: occurrence increments but stays read.
	if ok, err := ms.MarkRead("u1", first.ID); err != nil || !ok {
		t.Fatalf("mark read: ok=%v err=%v", ok, err)
	}
	second, err := ms.Upsert(SystemMessageInput{
		DedupeKey:  "runtime:funding:403:COINBUSDT",
		UserID:     "u1",
		Category:   MsgCategoryFunding,
		Severity:   MsgSeverityError,
		Title:      "资金费率拉取失败 (403)：COINBUSDT",
		Message:    "second",
		OccurredAt: t0.Add(time.Minute),
	})
	if err != nil {
		t.Fatalf("upsert 2: %v", err)
	}
	if second.ID != first.ID || second.OccurrenceCount != 2 || !second.IsRead || second.Message != "second" {
		t.Fatalf("unexpected second: %+v", second)
	}

	// Resolve, then emit again: reopens as unread.
	if ok, err := ms.SetResolved("u1", first.ID, true); err != nil || !ok {
		t.Fatalf("resolve: ok=%v err=%v", ok, err)
	}
	third, err := ms.Upsert(SystemMessageInput{
		DedupeKey:  "runtime:funding:403:COINBUSDT",
		UserID:     "u1",
		Category:   MsgCategoryFunding,
		Severity:   MsgSeverityError,
		Title:      "资金费率拉取失败 (403)：COINBUSDT",
		Message:    "third",
		OccurredAt: t0.Add(5 * time.Minute),
	})
	if err != nil {
		t.Fatalf("upsert 3: %v", err)
	}
	if third.OccurrenceCount != 3 || third.Resolved || third.IsRead {
		t.Fatalf("expected reopened unread row, got %+v", third)
	}
}

func TestSystemMessageScopingCountsAutoResolveAndPrune(t *testing.T) {
	st := newTestMessageStore(t)
	ms := st.SystemMessage()
	now := time.Now().UTC()

	// Global warning, u1 error, u2 info (info excluded from unread_alert).
	_, _ = ms.Upsert(SystemMessageInput{DedupeKey: "health_scan:global_warn", Category: MsgCategoryFactorMining, Severity: MsgSeverityWarning, Title: "Global warn", Origin: MsgOriginHealthScan, OccurredAt: now})
	_, _ = ms.Upsert(SystemMessageInput{DedupeKey: "health_scan:u1_err", UserID: "u1", Category: MsgCategoryTraderData, Severity: MsgSeverityError, Title: "U1 err", Origin: MsgOriginHealthScan, OccurredAt: now})
	_, _ = ms.Upsert(SystemMessageInput{DedupeKey: "runtime:info_only", UserID: "u1", Category: MsgCategoryMarketSource, Severity: MsgSeverityInfo, Title: "Info notice", Origin: MsgOriginRuntime, OccurredAt: now})
	_, _ = ms.Upsert(SystemMessageInput{DedupeKey: "health_scan:u2_err", UserID: "u2", Category: MsgCategoryAICall, Severity: MsgSeverityError, Title: "U2 err", Origin: MsgOriginHealthScan, OccurredAt: now})

	c1, err := ms.Counts("u1")
	if err != nil {
		t.Fatalf("counts u1: %v", err)
	}
	if c1.UnreadTotal != 3 || c1.UnreadAlert != 2 || c1.UnreadWarning != 1 || c1.UnreadError != 1 || c1.UnreadInfo != 1 {
		t.Fatalf("unexpected u1 counts: %+v", c1)
	}
	if ok, _ := ms.MarkRead("u2", 2); ok {
		t.Fatal("u2 must not mark u1 message read")
	}

	items, total, err := ms.List(SystemMessageFilter{UserID: "u1", Search: "global", Limit: 10})
	if err != nil || total != 1 || len(items) != 1 || items[0].DedupeKey != "health_scan:global_warn" {
		t.Fatalf("unexpected search result: total=%d items=%+v err=%v", total, items, err)
	}

	// Auto-resolve removes missing health_scan keys while keeping active ones and runtime rows.
	resolvedN, err := ms.AutoResolveMissingKeys("health_scan:", map[string]struct{}{"health_scan:global_warn": {}}, now)
	if err != nil || resolvedN != 2 {
		t.Fatalf("auto resolve: n=%d err=%v", resolvedN, err)
	}
	if err := ms.Prune(2, 0); err != nil {
		t.Fatalf("prune: %v", err)
	}
	all, totalAll, err := ms.List(SystemMessageFilter{UserID: "u1", Limit: 20})
	if err != nil {
		t.Fatalf("list after prune: %v", err)
	}
	if totalAll > 2 || len(all) > 2 {
		t.Fatalf("expected pruned rows <=2, got total=%d len=%d", totalAll, len(all))
	}
}
