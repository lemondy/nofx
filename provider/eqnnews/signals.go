package eqnnews

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"regexp"
	"sort"
	"strings"
	"sync"
	"time"

	"nofx/security"
)

const (
	signalFeedMaxEvents   = 500
	signalFeedMaxAge      = 24 * time.Hour
	signalOnDemandStale   = 30 * time.Second
	defaultSignalLookback = 60 * time.Minute

	MarketCrypto  = "crypto"
	MarketUSStock = "us_stock"
)

// SignalChannelKeys are the EquationNews channels intended for trading anomaly
// signals (crypto price/OI/major moves + US stock big moves).
var SignalChannelKeys = []string{"oi", "major", "pricechange", "tfmoves"}

var signalChannelSet = map[string]bool{
	"oi":          true,
	"major":       true,
	"pricechange": true,
	"tfmoves":     true,
}

// SignalEvent represents one parsed market-anomaly headline extracted from an
// EquationNews item for candidate-pool injection and event-driven cycle triggers.
type SignalEvent struct {
	No       int64     `json:"no"`
	Time     time.Time `json:"time"`
	Channels []string  `json:"channels"`
	Symbol   string    `json:"symbol"`   // e.g. "BTCUSDT" (crypto) or "GOOGL" (us_stock)
	RawCoin  string    `json:"raw_coin"` // e.g. "BTC" or "GOOGL"
	Headline string    `json:"headline"`
	Source   string    `json:"source"`
	Market   string    `json:"market"` // "crypto" | "us_stock"
}

var (
	usdtPairRe    = regexp.MustCompile(`\b([A-Z0-9]{2,15})USDT\b`)
	stockTickerRe = regexp.MustCompile(`(?:^|[\s🟢🔴🟡⚪️📈📉🚀🔥])([A-Z]{1,6})(?:\s*[（(])`)
)

// IsSignalChannel reports whether key is one of the 4 anomaly signal channels.
func IsSignalChannel(key string) bool {
	return signalChannelSet[strings.ToLower(strings.TrimSpace(key))]
}

// ExtractSignalEvents parses zero or more SignalEvents from one EquationNews item.
// Crypto channels (oi, major, pricechange) yield normalized <COIN>USDT symbols;
// tfmoves yields us_stock underlying tickers parsed from the headline prefix.
func ExtractSignalEvents(it NewsItem) []SignalEvent {
	var sigChannels []string
	hasTfmoves := false
	hasCryptoChan := false
	for _, rawCh := range it.Channels {
		ch := strings.ToLower(strings.TrimSpace(rawCh))
		if !signalChannelSet[ch] {
			continue
		}
		sigChannels = append(sigChannels, ch)
		if ch == "tfmoves" {
			hasTfmoves = true
		} else {
			hasCryptoChan = true
		}
	}
	if len(sigChannels) == 0 {
		return nil
	}

	evTime := parseNewsItemTime(it.Time)
	headline := compactSignalHeadline(it)

	if hasTfmoves && !hasCryptoChan {
		ticker := extractStockTicker(it.Zh)
		if ticker == "" {
			ticker = extractStockTicker(it.En)
		}
		if ticker == "" {
			return nil
		}
		return []SignalEvent{{
			No:       it.No,
			Time:     evTime,
			Channels: sigChannels,
			Symbol:   ticker,
			RawCoin:  ticker,
			Headline: headline,
			Source:   strings.TrimSpace(it.Source),
			Market:   "us_stock",
		}}
	}

	coins := collectCryptoCoins(it)
	if len(coins) == 0 {
		return nil
	}
	out := make([]SignalEvent, 0, len(coins))
	for _, raw := range coins {
		out = append(out, SignalEvent{
			No:       it.No,
			Time:     evTime,
			Channels: sigChannels,
			Symbol:   raw + "USDT",
			RawCoin:  raw,
			Headline: headline,
			Source:   strings.TrimSpace(it.Source),
			Market:   "crypto",
		})
	}
	return out
}

func collectCryptoCoins(it NewsItem) []string {
	seen := make(map[string]bool)
	var out []string
	add := func(raw string) {
		c := strings.ToUpper(strings.TrimSpace(raw))
		c = strings.TrimSuffix(c, "USDT")
		if c == "" || len(c) > 20 || seen[c] {
			return
		}
		seen[c] = true
		out = append(out, c)
	}
	for _, c := range it.Coins {
		add(c)
	}
	if len(out) == 0 {
		for _, text := range []string{it.Zh, it.En} {
			for _, m := range usdtPairRe.FindAllStringSubmatch(strings.ToUpper(text), -1) {
				if len(m) >= 2 {
					add(m[1])
				}
			}
		}
	}
	return out
}

func extractStockTicker(text string) string {
	m := stockTickerRe.FindStringSubmatch(strings.TrimSpace(text))
	if len(m) >= 2 {
		return strings.ToUpper(strings.TrimSpace(m[1]))
	}
	return ""
}

func parseNewsItemTime(raw string) time.Time {
	if raw != "" {
		if t, err := time.Parse(time.RFC3339Nano, raw); err == nil {
			return t
		}
		if t, err := time.Parse(time.RFC3339, raw); err == nil {
			return t
		}
	}
	return time.Now()
}

func compactSignalHeadline(it NewsItem) string {
	h := strings.TrimSpace(it.Zh)
	if h == "" {
		h = strings.TrimSpace(it.En)
	}
	return truncateRunes(h, 220)
}

// SignalFeed stores recent parsed anomaly signals in memory and fans out newly
// observed items to registered trading subscribers.
type SignalFeed struct {
	mu          sync.RWMutex
	events      []SignalEvent // ordered oldest -> newest
	lastNo      int64
	initialized bool
	lastFetchAt time.Time
	etag        string
	fetchMu     sync.Mutex

	subMu         sync.RWMutex
	nextSubID     int
	subscribers   map[int]func([]SignalEvent)
	consumerCheck func() bool
	nowFn         func() time.Time
	fetchFn       func(ctx context.Context) ([]NewsItem, error)
}

func newSignalFeed() *SignalFeed {
	return &SignalFeed{
		subscribers: make(map[int]func([]SignalEvent)),
	}
}

var defaultSignalFeed = newSignalFeed()

func (sf *SignalFeed) now() time.Time {
	if sf.nowFn != nil {
		return sf.nowFn()
	}
	return time.Now()
}

// SetSignalConsumerCheck registers a predicate reporting whether any running
// trader currently uses EquationNews as a coin source or event trigger.
func SetSignalConsumerCheck(fn func() bool) {
	defaultSignalFeed.subMu.Lock()
	defaultSignalFeed.consumerCheck = fn
	defaultSignalFeed.subMu.Unlock()
	WakePoller()
}

// SubscribeSignals registers a callback invoked asynchronously when new unseen
// signal events arrive after initial seeding. Returns an unsubscribe func.
func SubscribeSignals(fn func([]SignalEvent)) func() {
	if fn == nil {
		return func() {}
	}
	defaultSignalFeed.subMu.Lock()
	id := defaultSignalFeed.nextSubID
	defaultSignalFeed.nextSubID++
	defaultSignalFeed.subscribers[id] = fn
	defaultSignalFeed.subMu.Unlock()
	WakePoller()

	return func() {
		defaultSignalFeed.subMu.Lock()
		delete(defaultSignalFeed.subscribers, id)
		defaultSignalFeed.subMu.Unlock()
	}
}

func hasSignalConsumers() bool {
	defaultSignalFeed.subMu.RLock()
	fn := defaultSignalFeed.consumerCheck
	nSubs := len(defaultSignalFeed.subscribers)
	defaultSignalFeed.subMu.RUnlock()
	if fn != nil {
		return fn()
	}
	return nSubs > 0
}

// WakePoller pokes the background EquationNews poller so newly started traders
// immediately activate polling without waiting for a config save.
func WakePoller() {
	activeMu.RLock()
	p := activePoller
	activeMu.RUnlock()
	if p == nil {
		return
	}
	p.mu.Lock()
	ch := p.reloadCh
	p.mu.Unlock()
	if ch != nil {
		select {
		case ch <- struct{}{}:
		default:
		}
	}
}

// Ingest updates the rolling signal cache from raw EquationNews items and
// notifies subscribers for items strictly newer than lastNo (after seed).
func (sf *SignalFeed) Ingest(items []NewsItem) []SignalEvent {
	if len(items) == 0 {
		return nil
	}

	sorted := append([]NewsItem(nil), items...)
	sort.Slice(sorted, func(i, j int) bool { return sorted[i].No < sorted[j].No })

	now := sf.now()
	cutoff := now.Add(-signalFeedMaxAge)

	sf.mu.Lock()
	sf.lastFetchAt = now
	prevLastNo := sf.lastNo
	wasInit := sf.initialized

	var maxNo int64 = prevLastNo
	var newlyEmitted []SignalEvent

	existing := make(map[string]bool, len(sf.events))
	for _, ev := range sf.events {
		existing[fmt.Sprintf("%d|%s|%s", ev.No, ev.Market, ev.Symbol)] = true
	}

	for _, it := range sorted {
		if it.No > maxNo {
			maxNo = it.No
		}
		if wasInit && it.No <= prevLastNo {
			continue
		}
		parsed := ExtractSignalEvents(it)
		for _, ev := range parsed {
			if ev.Time.Before(cutoff) {
				continue
			}
			key := fmt.Sprintf("%d|%s|%s", ev.No, ev.Market, ev.Symbol)
			if !existing[key] {
				existing[key] = true
				sf.events = append(sf.events, ev)
			}
			if wasInit && it.No > prevLastNo {
				newlyEmitted = append(newlyEmitted, ev)
			}
		}
	}

	sf.lastNo = maxNo
	sf.initialized = true

	// Prune old events and bound total slice size.
	kept := sf.events[:0]
	for _, ev := range sf.events {
		if !ev.Time.Before(cutoff) {
			kept = append(kept, ev)
		}
	}
	sf.events = kept
	if len(sf.events) > signalFeedMaxEvents {
		sf.events = append([]SignalEvent(nil), sf.events[len(sf.events)-signalFeedMaxEvents:]...)
	}
	sf.mu.Unlock()

	if len(newlyEmitted) > 0 {
		sf.dispatch(newlyEmitted)
	}
	return newlyEmitted
}

func (sf *SignalFeed) dispatch(events []SignalEvent) {
	sf.subMu.RLock()
	subs := make([]func([]SignalEvent), 0, len(sf.subscribers))
	for _, fn := range sf.subscribers {
		subs = append(subs, fn)
	}
	sf.subMu.RUnlock()

	for _, fn := range subs {
		evCopy := append([]SignalEvent(nil), events...)
		go fn(evCopy)
	}
}

// Recent returns recent signals matching market ("crypto" | "us_stock" | "") and
// any of channels within lookback, ordered newest-first, capped at limit.
func (sf *SignalFeed) Recent(market string, channels []string, lookback time.Duration, limit int) []SignalEvent {
	if lookback <= 0 {
		lookback = defaultSignalLookback
	}
	cutoff := sf.now().Add(-lookback)

	chanSet := make(map[string]bool)
	for _, ch := range channels {
		c := strings.ToLower(strings.TrimSpace(ch))
		if signalChannelSet[c] {
			chanSet[c] = true
		}
	}
	if len(chanSet) == 0 {
		chanSet["oi"] = true
		chanSet["major"] = true
	}

	sf.mu.RLock()
	var matched []SignalEvent
	for i := len(sf.events) - 1; i >= 0; i-- {
		ev := sf.events[i]
		if ev.Time.Before(cutoff) {
			continue
		}
		if market != "" && ev.Market != market {
			continue
		}
		if !eventMatchesChannels(ev.Channels, chanSet) {
			continue
		}
		matched = append(matched, ev)
		if limit > 0 && len(matched) >= limit {
			break
		}
	}
	sf.mu.RUnlock()
	return matched
}

func eventMatchesChannels(evChannels []string, want map[string]bool) bool {
	for _, ch := range evChannels {
		if want[strings.ToLower(strings.TrimSpace(ch))] {
			return true
		}
	}
	return false
}

// QueryRecentSignals returns recent signals from the rolling cache, refreshing
// on-demand from EquationNews when the cache is uninitialized or stale.
func QueryRecentSignals(ctx context.Context, market string, channels []string, lookback time.Duration, limit int) ([]SignalEvent, error) {
	return defaultSignalFeed.query(ctx, market, channels, lookback, limit)
}

func (sf *SignalFeed) query(ctx context.Context, market string, channels []string, lookback time.Duration, limit int) ([]SignalEvent, error) {
	sf.mu.RLock()
	lastFetch := sf.lastFetchAt
	initialized := sf.initialized
	sf.mu.RUnlock()

	if !initialized || sf.now().Sub(lastFetch) > signalOnDemandStale {
		if err := sf.refresh(ctx); err != nil && !initialized {
			return nil, err
		}
	}
	return sf.Recent(market, channels, lookback, limit), nil
}

func (sf *SignalFeed) refresh(ctx context.Context) error {
	sf.fetchMu.Lock()
	defer sf.fetchMu.Unlock()

	sf.mu.RLock()
	initialized := sf.initialized
	lastFetch := sf.lastFetchAt
	etag := sf.etag
	fetchFn := sf.fetchFn
	sf.mu.RUnlock()

	if initialized && sf.now().Sub(lastFetch) <= signalOnDemandStale {
		return nil
	}

	if fetchFn != nil {
		items, err := fetchFn(ctx)
		if err != nil {
			return err
		}
		sf.Ingest(items)
		return nil
	}

	if ctx == nil {
		var cancel context.CancelFunc
		ctx, cancel = context.WithTimeout(context.Background(), 10*time.Second)
		defer cancel()
	}

	endpoint := fmt.Sprintf("%s/news?limit=%d", defaultBaseURL, multiChannelLimit)
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, endpoint, nil)
	if err != nil {
		return err
	}
	req.Header.Set("Accept", "application/json")
	if etag != "" {
		req.Header.Set("If-None-Match", etag)
	}

	resp, err := security.SafeHTTPClient(12 * time.Second).Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()

	if resp.StatusCode == http.StatusNotModified {
		sf.mu.Lock()
		sf.lastFetchAt = sf.now()
		sf.mu.Unlock()
		return nil
	}
	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("eqn.news status %d", resp.StatusCode)
	}

	body, err := io.ReadAll(io.LimitReader(resp.Body, maxBodyBytes+1))
	if err != nil {
		return err
	}
	if len(body) > maxBodyBytes {
		return fmt.Errorf("eqn.news response exceeded %d bytes", maxBodyBytes)
	}
	var parsed newsResponse
	if err := json.Unmarshal(body, &parsed); err != nil {
		return err
	}
	if newETag := strings.TrimSpace(resp.Header.Get("ETag")); newETag != "" {
		sf.mu.Lock()
		sf.etag = newETag
		sf.mu.Unlock()
	}
	sf.Ingest(parsed.Items)
	return nil
}
