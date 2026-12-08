package market

import (
	"encoding/json"
	"fmt"
	"net/http"
	"nofx/market/bnweight"
	"nofx/market/usstock"
	"nofx/security"
	"strconv"
	"strings"
	"sync"
	"time"
)

// ============================================================================
// Funding settlement HISTORY (distinct from the forward estimate).
//
// premiumIndex.lastFundingRate (see data.go getFundingRate) is the CONTINUOUS
// forward estimate for the NEXT settlement. The rollover condition of the
// short-crowding rule ("费率刚从高位回落") is about the sequence of SETTLED
// rates vs that live forward value — so the signal layer needs the real
// settlement history, not just the drifting estimate (user review 2026-09-15
// point 6: the prompt demanded funding_rollover but no structured-signal
// field could verify it, leaving only the scanner's snapshot pattern text —
// which the prompt itself demotes to "辅助证据").
// ============================================================================

// fundingHistoryCache is one symbol's settled funding rates, oldest→newest.
type fundingHistoryCache struct {
	Rates     []float64
	Times     []int64 // fundingTime ms, parallel to Rates
	UpdatedAt time.Time
}

var (
	fundingHistoryMap sync.Map // map[string]*fundingHistoryCache
	frHistoryTTL      = 5 * time.Minute
)

// fundingHistory returns the symbol's recent SETTLED funding rates (oldest →
// newest). Cached for 5 minutes — same freshness contract as the live-rate
// cache, so the rollover verdict and the displayed forward rate are never
// more than a cache-TTL apart. ok=false on fetch failure: the caller must
// treat the rollover condition as UNKNOWN, never as "not rolled over".
func fundingHistory(symbol string) (rates []float64, times []int64, ok bool) {
	if cached, hit := fundingHistoryMap.Load(symbol); hit {
		c := cached.(*fundingHistoryCache)
		if time.Since(c.UpdatedAt) < frHistoryTTL {
			return c.Rates, c.Times, true
		}
	}
	var raw []struct {
		FundingRate string `json:"fundingRate"`
		FundingTime int64  `json:"fundingTime"`
	}
	if err := binanceGetJSON("/fapi/v1/fundingRate?symbol="+symbol+"&limit=6", &raw); err != nil || len(raw) == 0 {
		return nil, nil, false
	}
	rates = make([]float64, 0, len(raw))
	times = make([]int64, 0, len(raw))
	for _, p := range raw {
		v, err := strconv.ParseFloat(p.FundingRate, 64)
		if err != nil {
			continue
		}
		rates = append(rates, v)
		times = append(times, p.FundingTime)
	}
	if len(rates) == 0 {
		return nil, nil, false
	}
	fundingHistoryMap.Store(symbol, &fundingHistoryCache{Rates: rates, Times: times, UpdatedAt: time.Now()})
	return rates, times, true
}

// FundingRolloverDetected is the single program definition of "funding rate
// has rolled over from a high" (user review 2026-09-15 point 6): the rate
// SETTLED 3 intervals ago was above the crowding-relevant threshold and the
// LIVE forward rate is now below it — crowded longs starting to unwind.
// prev = the historical settled reference, cur = live forward estimate,
// periodThreshold = raw decimal per settlement interval (already scaled to
// the symbol's real interval by the caller). The short scanner and the
// structured signal must both route through this function so the scanner's
// "资金费率回落" pattern and derivatives.funding_rollover can never disagree
// by definition.
func FundingRolloverDetected(prev, cur, periodThreshold float64) bool {
	return prev > periodThreshold && cur < prev
}

// IsUSMarketWeekend reports whether `now` falls inside the US 5×23 weekend
// closure in US Eastern time (Fri >= 20:00 ET, all Saturday, Sun < 21:00 ET).
// (The trader's gate delegates here so prompt-side and execution-side share
// one calendar definition.)
func IsUSMarketWeekend(now time.Time) bool {
	loc, err := time.LoadLocation("America/New_York")
	if err != nil {
		// IANA data unavailable: fall back to a fixed UTC-5 estimate.
		loc = time.FixedZone("EST", -5*3600)
	}
	et := now.In(loc)
	switch et.Weekday() {
	case time.Friday:
		return et.Hour() >= 20
	case time.Saturday:
		return true
	case time.Sunday:
		return et.Hour() < 21
	default:
		return false
	}
}

// ============================================================================
// Binance tokenized-stock ("bstock") classification for PROMPT-side use.
// Authoritative source is exchangeInfo underlyingSubType containing "Stocks"
// — the same rule the trader/binance executor gate applies. Cached 24h; a
// fetch failure reports false (fail-open: the executor still rejects the
// order, the prompt just doesn't pre-block the direction).
// ============================================================================

var (
	bstockSymbols   map[string]bool
	usEquitySymbols map[string]bool // EQUITY/PREMARKET underlyingType only — US-session weighting set
	binanceListed   map[string]bool // EVERY symbol Binance futures lists — the xyz-routing check
	bstockMu        sync.RWMutex
	bstockLoaded    time.Time
	bstockLoadError time.Time
)

const (
	bstockTTL        = 24 * time.Hour
	bstockRetryEvery = 1 * time.Hour
)

func loadBStockSymbols() map[string]bool {
	bstockMu.RLock()
	set := bstockSymbols
	fresh := set != nil && time.Since(bstockLoaded) < bstockTTL
	lastErr := !bstockLoadError.IsZero() && time.Since(bstockLoadError) < bstockRetryEvery
	bstockMu.RUnlock()
	if fresh || lastErr {
		return set
	}
	var info struct {
		Symbols []struct {
			Symbol            string   `json:"symbol"`
			UnderlyingType    string   `json:"underlyingType"`
			UnderlyingSubType []string `json:"underlyingSubType"`
		} `json:"symbols"`
	}
	if err := binanceGetJSON("/fapi/v1/exchangeInfo", &info); err != nil || len(info.Symbols) == 0 {
		bstockMu.Lock()
		bstockLoadError = time.Now()
		bstockMu.Unlock()
		return set // possibly nil — caller fails open
	}
	next := map[string]bool{}
	usNext := map[string]bool{}
	allNext := map[string]bool{}
	for _, s := range info.Symbols {
		if isStockClassification(s.UnderlyingType, s.UnderlyingSubType) {
			next[s.Symbol] = true
		}
		if s.UnderlyingType == "EQUITY" || s.UnderlyingType == "PREMARKET" {
			usNext[s.Symbol] = true
		}
		allNext[s.Symbol] = true
	}
	bstockMu.Lock()
	bstockSymbols = next
	usEquitySymbols = usNext
	binanceListed = allNext
	bstockLoaded = time.Now()
	bstockLoadError = time.Time{}
	bstockMu.Unlock()
	return next
}

// SetEquityClassificationForTesting pins the COMPLETE classification state
// used by IsBStockSymbol / IsUSEquitySymbol / binanceListsNative — tests
// must not depend on live exchangeInfo. R11 (2026-09-26 review): the first
// version left bstockSymbols EMPTY while IsBStockSymbol reads it, so
// IsBStockSymbol/IsUSEquitySymbol returned false for the injected symbol and
// the stock-band tests silently exercised the crypto path. "all" populates
// BOTH the bstock set and the native-listing set (a stock IS listed on
// Binance by definition), "us" the US-equity subset. nil,nil clears
// everything back to the live-reload path.
func SetEquityClassificationForTesting(all, us map[string]bool) {
	bstockMu.Lock()
	defer bstockMu.Unlock()
	if all == nil && us == nil {
		bstockSymbols = nil
		usEquitySymbols = nil
		binanceListed = nil
		bstockLoaded = time.Time{}
		return
	}
	next := map[string]bool{}
	for sym := range all {
		next[sym] = true
	}
	for sym := range us {
		next[sym] = true
	}
	bstockSymbols = next
	usNext := map[string]bool{}
	for sym := range us {
		usNext[sym] = true
	}
	usEquitySymbols = usNext
	allNext := map[string]bool{}
	for sym := range next {
		allNext[sym] = true
	}
	binanceListed = allNext
	bstockLoaded = time.Now()
}

// binanceListsNative reports whether BASE (no USDT suffix) trades as a
// native Binance futures perp. Nil cache (classification never loaded /
// fetch failed) → false: callers fall back to their legacy routing.
func binanceListsNative(base string) bool {
	bstockMu.RLock()
	defer bstockMu.RUnlock()
	if binanceListed == nil {
		return false
	}
	return binanceListed[base+"USDT"]
}

// isStockClassification is the single classification predicate (2026-09-23
// fix): Binance RENAMED the classification — underlyingSubType "Stocks" is
// gone, equity tokens now carry underlyingType EQUITY/PREMARKET/KR_EQUITY/
// HK_EQUITY/CN_EQUITY (verified live 2026-09-23: 703 COIN / 163 EQUITY /
// 8 COMMODITY / 0 "Stocks"). The old subType-only matcher matched NOTHING,
// silently disabling every stock gate that keys on it (weekend no-open,
// STOCK_WEEKEND). Accept the new types plus the legacy subType for safety.
func isStockClassification(underlyingType string, subTypes []string) bool {
	switch underlyingType {
	case "EQUITY", "PREMARKET", "KR_EQUITY", "HK_EQUITY", "CN_EQUITY":
		return true
	}
	for _, st := range subTypes {
		if strings.EqualFold(st, "Stocks") || strings.Contains(strings.ToLower(st), "stock") {
			return true
		}
	}
	return false
}

// IsUSEquitySymbol reports whether the symbol is a token of a US-listed
// equity (or its pre-market token) — the set the US-session weighting
// applies to. KR/HK/CN equity tokens follow their home calendars, not the
// US session, and are deliberately excluded here.
func IsUSEquitySymbol(symbol string) bool {
	set := loadBStockSymbols()
	if set == nil {
		return false
	}
	return set[strings.ToUpper(symbol)] && usEquitySymbols[strings.ToUpper(symbol)]
}

// IsUSMarketOpen reports whether `now` falls inside US regular trading
// hours (Eastern 09:30–16:00, or 09:30–13:00 on early-close days) on an NYSE
// trading day — the session the equity tokens track their underlying most
// tightly and where the session weighting applies. Holidays (computed by rule
// in market/usstock) are closed, not just weekends.
func IsUSMarketOpen(now time.Time) bool {
	return usstock.SessionAt(now) == usstock.SessionRegular
}

// IsBStockSymbol reports whether the futures symbol is a Binance tokenized
// stock (DELLUSDT/SKHYUSDT/…). Unknown/unfetchable → false (fail-open, same
// contract as the executor gate).
func IsBStockSymbol(symbol string) bool {
	set := loadBStockSymbols()
	if set == nil {
		return false
	}
	return set[strings.ToUpper(symbol)]
}

// ============================================================================
// Funding settlement events for a time range (paper futures simulator).
// ============================================================================

// FundingSettlement is one SETTLED funding event of a perpetual contract.
type FundingSettlement struct {
	Time      time.Time // fundingTime (UTC)
	Rate      float64   // settled funding rate for the interval (decimal, +ve = longs pay)
	MarkPrice float64   // mark price at settlement; 0 when the venue omitted it
}

// fundingRatePageLimit is the documented maximum of /fapi/v1/fundingRate.
const fundingRatePageLimit = 1000

const binanceFuturesFundingURL = "https://fapi.binance.com/fapi/v1/fundingRate"

// GetFundingSettlementsPriority returns the symbol's settled funding events with
// fundingTime in [start, end], oldest first, via the public endpoint
// GET /fapi/v1/fundingRate (own bnweight bucket, registered by the transport
// wrapper like every other public call). It returns at most one page
// (fundingRatePageLimit events); callers continue from the last event time.
func GetFundingSettlementsPriority(symbol string, start, end time.Time, prio bnweight.Priority) ([]FundingSettlement, error) {
	symbol = Normalize(symbol)
	if !end.After(start) {
		return nil, nil
	}
	client := &http.Client{Timeout: 15 * time.Second, Transport: bnweight.Wrap(nil, prio)}
	req, err := http.NewRequest("GET", binanceFuturesFundingURL, nil)
	if err != nil {
		return nil, err
	}
	q := req.URL.Query()
	q.Set("symbol", symbol)
	q.Set("startTime", strconv.FormatInt(start.UnixMilli(), 10))
	q.Set("endTime", strconv.FormatInt(end.UnixMilli(), 10))
	q.Set("limit", strconv.Itoa(fundingRatePageLimit))
	req.URL.RawQuery = q.Encode()
	resp, err := client.Do(req)
	if err != nil {
		return nil, err
	}
	body, err := security.ReadResponseBody(resp.Body)
	resp.Body.Close()
	if err != nil {
		return nil, err
	}
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("binance fundingRate api returned status %d: %s", resp.StatusCode, string(body))
	}
	return parseFundingSettlements(body)
}

// parseFundingSettlements decodes the fundingRate payload; entries with an
// unparsable rate are an error (a silently skipped event would never be charged).
func parseFundingSettlements(body []byte) ([]FundingSettlement, error) {
	var raw []struct {
		FundingRate string `json:"fundingRate"`
		FundingTime int64  `json:"fundingTime"`
		MarkPrice   string `json:"markPrice"`
	}
	if err := json.Unmarshal(body, &raw); err != nil {
		return nil, err
	}
	out := make([]FundingSettlement, 0, len(raw))
	for i, r := range raw {
		rate, err := strconv.ParseFloat(r.FundingRate, 64)
		if err != nil || r.FundingTime <= 0 {
			return nil, fmt.Errorf("invalid funding event %d: rate=%q time=%d", i, r.FundingRate, r.FundingTime)
		}
		mark := 0.0
		if r.MarkPrice != "" {
			mark, _ = strconv.ParseFloat(r.MarkPrice, 64)
		}
		out = append(out, FundingSettlement{Time: time.UnixMilli(r.FundingTime).UTC(), Rate: rate, MarkPrice: mark})
	}
	return out, nil
}
