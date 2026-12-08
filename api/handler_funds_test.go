package api

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"net/url"
	"nofx/fundsledger"
	"nofx/store"
	"nofx/trader/types"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

func fundsFixture(t *testing.T) (*Server, http.Handler, string) {
	t.Helper()
	srv, r, token, _, traderID := idorFixture(t)
	r.GET("/api/funds/overview", srv.authMiddleware(), srv.handleFundsOverview)
	now := time.Now().UTC()
	if err := srv.store.GormDB().Model(&store.Trader{}).Where("id = ?", traderID).Updates(map[string]interface{}{"exchange_id": "live", "initial_balance": 100}).Error; err != nil {
		t.Fatal(err)
	}
	for _, e := range []store.Exchange{{ID: "live", UserID: "user-aaa", Name: "Binance", ExchangeType: "binance"}, {ID: "paper", UserID: "user-aaa", Name: "Paper", ExchangeType: "paper"}} {
		if err := srv.store.GormDB().Create(&e).Error; err != nil {
			t.Fatal(err)
		}
	}
	if err := srv.store.Trader().Create(&store.Trader{ID: "paper-a", UserID: "user-aaa", Name: "paper", ExchangeID: "paper", InitialBalance: 10000}); err != nil {
		t.Fatal(err)
	}
	for _, r := range []struct {
		id     string
		equity float64
	}{{traderID, 110}, {"trader-B", 9999}, {"paper-a", 20000}} {
		for i, eq := range []float64{100, r.equity} {
			if err := srv.store.Equity().Save(&store.EquitySnapshot{TraderID: r.id, Timestamp: now.Add(time.Duration(-2+i) * time.Hour), TotalEquity: eq}); err != nil {
				t.Fatal(err)
			}
		}
	}
	return srv, r, token
}
func fundsRequest(r http.Handler, token, query string) *httptest.ResponseRecorder {
	req := httptest.NewRequest("GET", "/api/funds/overview"+query, nil)
	if token != "" {
		req.Header.Set("Authorization", "Bearer "+token)
	}
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	return w
}
func TestFundsValidationAuthAndIsolation(t *testing.T) {
	_, r, token := fundsFixture(t)
	for _, q := range []string{"?days=0", "?days=366", "?days=-1", "?days=1.5", "?days=abc", "?days=", "?days=7&days=8", "?tz=Invalid/Zone", "?tz=Local", "?tz=", "?include_paper=2", "?include_paper="} {
		w := fundsRequest(r, token, q)
		if w.Code != 400 {
			t.Errorf("%s got %d: %s", q, w.Code, w.Body.String())
		}
	}
	if w := fundsRequest(r, "", ""); w.Code != 401 {
		t.Fatal(w.Code, w.Body.String())
	}
	for _, q := range []string{"", "?days=1&tz=UTC", "?days=365&tz=" + url.QueryEscape("Asia/Shanghai"), "?trader_id=trader-B"} {
		w := fundsRequest(r, token, q)
		if w.Code != 200 {
			t.Fatal(w.Code, w.Body.String())
		}
		var out fundsledger.Overview
		if err := json.Unmarshal(w.Body.Bytes(), &out); err != nil {
			t.Fatal(err)
		}
		if len(out.Accounts) != 1 || out.Accounts[0].TraderID != "trader-A" || out.Totals.CurrentEquity != 110 || strings.Contains(w.Body.String(), "trader-B") {
			t.Fatal(w.Body.String())
		}
	}
	w := fundsRequest(r, token, "?include_paper=1")
	var out fundsledger.Overview
	if err := json.Unmarshal(w.Body.Bytes(), &out); err != nil {
		t.Fatal(err)
	}
	if len(out.Accounts) != 2 || out.Totals.CurrentEquity != 110 {
		t.Fatal(w.Body.String())
	}
	if len(out.Accounts[0].Warnings) == 0 {
		t.Fatal("unloaded reader must be a warning, not HTTP failure")
	}
}

type fundsReaderFunc func(context.Context, time.Time, time.Time) ([]fundsledger.Income, error)

func (f fundsReaderFunc) ReadIncomeHistory(ctx context.Context, s, e time.Time) ([]fundsledger.Income, error) {
	return f(ctx, s, e)
}

func TestFundsSyncBackfillIncrementOverlapAndPartialRetry(t *testing.T) {
	srv, _, _ := fundsFixture(t)
	now := time.Now().UTC()
	state := srv.fundsSyncEntry("fixture")
	calls := 0
	reader := fundsReaderFunc(func(_ context.Context, start, end time.Time) ([]fundsledger.Income, error) {
		calls++
		if calls == 1 && !start.Equal(now.AddDate(0, 0, -90)) {
			t.Fatal(start)
		}
		if !end.Equal(now) {
			t.Fatal(end)
		}
		return []fundsledger.Income{{TranID: "t", IncomeType: "TRANSFER", Asset: "USDT", Amount: 500, TimeMS: now.Add(-2 * time.Hour).UnixMilli()}}, nil
	})
	srv.readFundsIncome(context.Background(), "sync", fundsledger.LiveFutures, now, state, reader)
	latest := now.Add(-2 * time.Hour).Truncate(time.Millisecond)
	reader = fundsReaderFunc(func(_ context.Context, start, end time.Time) ([]fundsledger.Income, error) {
		if !start.Equal(latest.Add(-time.Hour)) {
			t.Fatalf("overlap %s", start)
		}
		return []fundsledger.Income{{TranID: "partial", IncomeType: "TRANSFER", Asset: "USDT", Amount: 10, TimeMS: now.Add(-time.Hour).UnixMilli()}}, types.ErrIncomeHistoryUnavailable
	})
	warnings := srv.readFundsIncome(context.Background(), "sync", fundsledger.LiveFutures, now, state, reader)
	if len(warnings) < 2 {
		t.Fatal(warnings)
	}
	// A partially saved recent row must not advance past the failed window.
	reader = fundsReaderFunc(func(_ context.Context, start, end time.Time) ([]fundsledger.Income, error) {
		if !start.Equal(latest.Add(-time.Hour)) {
			t.Fatalf("lost failed window: %s", start)
		}
		return nil, nil
	})
	srv.readFundsIncome(context.Background(), "sync", fundsledger.LiveFutures, now, state, reader)
	if !state.retryFrom[fundsledger.LiveFutures].IsZero() {
		t.Fatal(state.retryFrom)
	}
	rows, err := srv.store.AccountIncome().List("sync", 0, now.UnixMilli())
	if err != nil || len(rows) != 2 {
		t.Fatal(rows, err)
	}
	// Spot starts its own 90-day cursor even on the same exchange ID.
	reader = fundsReaderFunc(func(_ context.Context, start, end time.Time) ([]fundsledger.Income, error) {
		if !start.Equal(now.AddDate(0, 0, -90)) {
			t.Fatal(start)
		}
		return nil, errors.New("permission denied")
	})
	if len(srv.readFundsIncome(context.Background(), "sync", fundsledger.LiveSpot, now, state, reader)) == 0 {
		t.Fatal("missing spot warning")
	}
}
func TestFundsSyncSerializesAndThrottlesExchangeIncludingBothWallets(t *testing.T) {
	srv := &Server{}
	state := srv.fundsSyncEntry("u/e")
	account := fundsSyncAccount{exchangeID: "e", traders: map[string]string{fundsledger.LiveFutures: "f", fundsledger.LiveSpot: "s"}}
	now := time.Now()
	var calls atomic.Int64
	var wg sync.WaitGroup
	read := func(kind, id string) []string { calls.Add(1); return []string{kind} }
	for i := 0; i < 20; i++ {
		wg.Add(1)
		go func() { defer wg.Done(); runFundsSync(state, account, now, read) }()
	}
	wg.Wait()
	if calls.Load() != 2 {
		t.Fatal(calls.Load())
	}
	runFundsSync(state, account, now.Add(15*time.Minute-time.Nanosecond), read)
	if calls.Load() != 2 {
		t.Fatal(calls.Load())
	}
	got := runFundsSync(state, account, now.Add(15*time.Minute), read)
	if calls.Load() != 4 {
		t.Fatal(calls.Load())
	}
	got[fundsledger.LiveSpot][0] = "changed"
	if state.warnings[fundsledger.LiveSpot][0] == "changed" {
		t.Fatal("returned mutable cache")
	}
}

func TestFundsForeignExchangeReferenceCannotLeakIncome(t *testing.T) {
	srv, r, token := fundsFixture(t)
	now := time.Now().UTC()
	if err := srv.store.GormDB().Create(&store.Exchange{ID: "foreign-exchange", UserID: "user-bbb", Name: "secret", ExchangeType: "binance"}).Error; err != nil {
		t.Fatal(err)
	}
	if err := srv.store.GormDB().Model(&store.Trader{}).Where("id = ?", "trader-A").Update("exchange_id", "foreign-exchange").Error; err != nil {
		t.Fatal(err)
	}
	if err := srv.store.AccountIncome().Save("foreign-exchange", []fundsledger.Income{{TranID: "secret-income", IncomeType: "TRANSFER", Asset: "USDT", Amount: 999, TimeMS: now.Add(-90 * time.Minute).UnixMilli()}}); err != nil {
		t.Fatal(err)
	}
	w := fundsRequest(r, token, "")
	if w.Code != 200 {
		t.Fatal(w.Body.String())
	}
	if strings.Contains(w.Body.String(), "secret-income") || strings.Contains(w.Body.String(), "secret") {
		t.Fatal(w.Body.String())
	}
}

type fakeFundsClient struct {
	incomeFn  func(context.Context, time.Time, time.Time) ([]fundsledger.Income, error)
	balanceFn func() (map[string]interface{}, error)
}

func (f fakeFundsClient) ReadIncomeHistory(ctx context.Context, s, e time.Time) ([]fundsledger.Income, error) {
	return f.incomeFn(ctx, s, e)
}

func (f fakeFundsClient) GetBalance() (map[string]interface{}, error) {
	return f.balanceFn()
}

func TestFundsSyncProbesLiveBalanceOnlyWhenStale(t *testing.T) {
	srv, _, _ := fundsFixture(t)
	now := time.Now().UTC().Truncate(time.Millisecond)
	state := srv.fundsSyncEntry("u/e")
	var balCalls atomic.Int64

	client := fakeFundsClient{
		incomeFn: func(_ context.Context, start, end time.Time) ([]fundsledger.Income, error) {
			return []fundsledger.Income{
				{TranID: "tr-post", IncomeType: "TRANSFER", Asset: "USDT", Amount: -165, TimeMS: now.Add(-1 * time.Hour).UnixMilli()},
				{TranID: "pnl-post", IncomeType: "REALIZED_PNL", Asset: "USDT", Amount: 89, TimeMS: now.Add(-30 * time.Minute).UnixMilli()},
			}, nil
		},
		balanceFn: func() (map[string]interface{}, error) {
			balCalls.Add(1)
			return map[string]interface{}{
				"totalEquity":           314.0,
				"totalUnrealizedProfit": 2.5,
			}, nil
		},
	}

	// Stale wallet probes balance and caches live snapshot.
	warnings := srv.syncFundsWallet(context.Background(), "live", fundsledger.LiveFutures, true, now, state, client, client)
	if balCalls.Load() != 1 {
		t.Fatalf("expected 1 balance probe when stale, got %d", balCalls.Load())
	}
	if len(warnings) != 1 || !strings.Contains(warnings[0], "三个月") {
		t.Fatalf("unexpected warnings: %v", warnings)
	}
	snap := state.balances[fundsledger.LiveFutures]
	if snap == nil || snap.Equity != 314.0 || snap.Unrealized != 2.5 || !snap.Time.Equal(now) {
		t.Fatalf("unexpected live snapshot: %+v", snap)
	}

	// Fresh wallet clears stale live balance cache and skips GetBalance().
	warnings = srv.syncFundsWallet(context.Background(), "live", fundsledger.LiveFutures, false, now.Add(time.Minute), state, client, client)
	if balCalls.Load() != 1 {
		t.Fatalf("fresh wallet must not probe balance, got %d calls", balCalls.Load())
	}
	if state.balances[fundsledger.LiveFutures] != nil {
		t.Fatalf("expected nil cached balance when fresh, got %+v", state.balances[fundsledger.LiveFutures])
	}
	if len(warnings) != 1 {
		t.Fatalf("unexpected warnings on fresh wallet: %v", warnings)
	}

	// Balance probe failure warns cleanly without breaking income sync.
	failing := fakeFundsClient{
		incomeFn: client.incomeFn,
		balanceFn: func() (map[string]interface{}, error) {
			return nil, errors.New("exchange timeout")
		},
	}
	warnings = srv.syncFundsWallet(context.Background(), "live", fundsledger.LiveFutures, true, now.Add(2*time.Minute), state, failing, failing)
	if len(warnings) < 2 || !strings.Contains(strings.Join(warnings, "\n"), "余额读取失败") {
		t.Fatalf("expected balance probe failure warning, got %v", warnings)
	}
}
