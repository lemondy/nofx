package paper

import (
	"encoding/json"
	"io"
	"net/http"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/adshao/go-binance/v2/futures"
)

type rtFunc func(*http.Request) (*http.Response, error)

func (f rtFunc) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

func jsonResp(status int, v any) *http.Response {
	b, _ := json.Marshal(v)
	return &http.Response{
		StatusCode: status,
		Header:     http.Header{"Content-Type": {"application/json"}},
		Body:       io.NopCloser(strings.NewReader(string(b))),
	}
}

func TestPaperQuantityRulesCacheDiskAndStaleGrace(t *testing.T) {
	oldPath := PaperRulesCachePath
	PaperRulesCachePath = filepath.Join(t.TempDir(), "paper_rules.json")
	t.Cleanup(func() { PaperRulesCachePath = oldPath })

	const baseURL = "https://paper-rules-cache-test.invalid"
	sharedPaperRules.Lock()
	delete(sharedPaperRules.entries, baseURL)
	sharedPaperRules.Unlock()

	var calls atomic.Int32
	var fail atomic.Bool
	tr := rtFunc(func(r *http.Request) (*http.Response, error) {
		if r.URL.Path != "/fapi/v1/exchangeInfo" {
			return jsonResp(http.StatusNotFound, map[string]string{"msg": "not found"}), nil
		}
		calls.Add(1)
		if fail.Load() {
			return jsonResp(http.StatusInternalServerError, map[string]string{"msg": "upstream down"}), nil
		}
		return jsonResp(http.StatusOK, map[string]any{
			"symbols": []map[string]any{
				{
					"symbol": "BTCUSDT",
					"filters": []map[string]any{
						{"filterType": "PRICE_FILTER", "tickSize": "0.10"},
						{"filterType": "LOT_SIZE", "stepSize": "0.001", "minQty": "0.001", "maxQty": "100"},
						{"filterType": "MIN_NOTIONAL", "notional": "5"},
					},
				},
				{
					"symbol": "ETHUSDT",
					"filters": []map[string]any{
						{"filterType": "LOT_SIZE", "stepSize": "0.01", "minQty": "0.01", "maxQty": "1000"},
						{"filterType": "MIN_NOTIONAL", "notional": "20"},
					},
				},
			},
		}), nil
	})

	now := time.Date(2026, 11, 28, 12, 0, 0, 0, time.UTC)
	newSrc := func() *marketPriceSource {
		c := futures.NewClient("", "")
		c.BaseURL = baseURL
		c.HTTPClient = &http.Client{Transport: tr}
		return &marketPriceSource{client: c, nowFn: func() time.Time { return now }}
	}

	s1 := newSrc()
	s2 := newSrc()
	rule, err := s1.QuantityRules("BTCUSDT")
	if err != nil || rule.StepSize != "0.001" || rule.MinNotional != 5 {
		t.Fatalf("BTCUSDT rule=%+v err=%v", rule, err)
	}
	// Different symbol and second instance must hit the shared in-memory cache.
	rule2, err := s2.QuantityRules("ETHUSDT")
	if err != nil || rule2.StepSize != "0.01" || rule2.MinNotional != 20 {
		t.Fatalf("ETHUSDT rule=%+v err=%v", rule2, err)
	}
	if got := calls.Load(); got != 1 {
		t.Fatalf("expected 1 exchangeInfo call across symbols/instances, got %d", got)
	}

	// Missing symbol refresh must obey 5m backoff so it cannot hammer exchangeInfo.
	if _, err := s1.QuantityRules("NOPEUSDT"); err == nil {
		t.Fatal("expected error for unknown symbol")
	}
	if _, err := s1.QuantityRules("NOPEUSDT"); err == nil {
		t.Fatal("expected error for unknown symbol")
	}
	if got := calls.Load(); got != 1 {
		t.Fatalf("missing symbol triggered unthrottled refresh: calls=%d", got)
	}

	// Simulate restart with fresh shared map but persisted disk cache.
	sharedPaperRules.Lock()
	delete(sharedPaperRules.entries, baseURL)
	sharedPaperRules.Unlock()

	s3 := newSrc()
	if _, err := s3.QuantityRules("BTCUSDT"); err != nil {
		t.Fatalf("disk cache load failed: %v", err)
	}
	if got := calls.Load(); got != 1 {
		t.Fatalf("expected disk cache hit on restart, got calls=%d", got)
	}

	// Expire 24h TTL while upstream fails -> should serve 7d stale grace without failing.
	now = now.Add(25 * time.Hour)
	fail.Store(true)
	if r, err := s3.QuantityRules("BTCUSDT"); err != nil || r.StepSize != "0.001" {
		t.Fatalf("stale grace failed: r=%+v err=%v", r, err)
	}
	if got := calls.Load(); got != 2 {
		t.Fatalf("expected 1 failed refresh attempt, got %d", got)
	}
}

func TestPaperPriceBatchCacheAndFallback(t *testing.T) {
	const baseURL = "https://paper-price-cache-test.invalid"
	sharedPaperPrices.Lock()
	delete(sharedPaperPrices.entries, baseURL)
	sharedPaperPrices.Unlock()

	var batchCalls, singleCalls atomic.Int32
	var emptyBatch atomic.Bool
	tr := rtFunc(func(r *http.Request) (*http.Response, error) {
		if r.URL.Path != "/fapi/v2/ticker/price" && r.URL.Path != "/fapi/v1/ticker/price" {
			return jsonResp(http.StatusNotFound, map[string]string{"msg": "not found"}), nil
		}
		if sym := r.URL.Query().Get("symbol"); sym != "" {
			singleCalls.Add(1)
			return jsonResp(http.StatusOK, []map[string]string{{"symbol": sym, "price": "123.45"}}), nil
		}
		batchCalls.Add(1)
		if emptyBatch.Load() {
			return jsonResp(http.StatusOK, []map[string]string{}), nil
		}
		return jsonResp(http.StatusOK, []map[string]string{
			{"symbol": "BTCUSDT", "price": "95000.5"},
			{"symbol": "ETHUSDT", "price": "3500.25"},
		}), nil
	})

	now := time.Date(2026, 11, 28, 12, 0, 0, 0, time.UTC)
	newSrc := func() *marketPriceSource {
		c := futures.NewClient("", "")
		c.BaseURL = baseURL
		c.HTTPClient = &http.Client{Transport: tr}
		return &marketPriceSource{client: c, nowFn: func() time.Time { return now }}
	}

	s1, s2 := newSrc(), newSrc()
	p1, err := s1.Price("BTCUSDT")
	if err != nil || p1 != 95000.5 {
		t.Fatalf("BTC price=%v err=%v", p1, err)
	}
	p2, err := s2.Price("ETHUSDT")
	if err != nil || p2 != 3500.25 {
		t.Fatalf("ETH price=%v err=%v", p2, err)
	}
	if batchCalls.Load() != 1 || singleCalls.Load() != 0 {
		t.Fatalf("expected 1 batch call and 0 single calls, got batch=%d single=%d", batchCalls.Load(), singleCalls.Load())
	}

	now = now.Add(paperPriceCacheTTL)
	if _, err := s1.Price("BTCUSDT"); err != nil {
		t.Fatal(err)
	}
	if batchCalls.Load() != 2 {
		t.Fatalf("expected batch refresh after TTL, got %d", batchCalls.Load())
	}

	// If batch returns empty, single-symbol fallback still resolves.
	now = now.Add(paperPriceCacheTTL)
	emptyBatch.Store(true)
	p3, err := s1.Price("SOLUSDT")
	if err != nil || p3 != 123.45 || singleCalls.Load() != 1 {
		t.Fatalf("fallback price=%v err=%v singleCalls=%d", p3, err, singleCalls.Load())
	}
}
