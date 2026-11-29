package paper

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strconv"
	"sync"
	"time"

	"github.com/adshao/go-binance/v2/futures"
	"golang.org/x/sync/singleflight"
	"nofx/logger"
)

const (
	paperRulesTTL            = 24 * time.Hour
	paperRulesStaleGrace     = 7 * 24 * time.Hour
	paperRulesRefreshBackoff = 5 * time.Minute
	paperRulesVersion        = 1
)

// PaperRulesCachePath persists public futures exchangeInfo rules parsed for
// paper simulation. Empty disables disk persistence (e.g. in isolated tests).
var PaperRulesCachePath = "data/cache/paper_exchange_info.json"

var sharedPaperRules = struct {
	sync.Mutex
	entries map[string]*paperRulesEntry
}{entries: make(map[string]*paperRulesEntry)}

type paperRulesEntry struct {
	baseURL     string
	mu          sync.Mutex
	flight      singleflight.Group
	rules       map[string]QuantityRule
	fetchedAt   time.Time
	diskLoaded  bool
	lastAttempt time.Time
	lastErr     error
	warnedStale bool
}

type paperRulesDisk struct {
	Version   int                     `json:"version"`
	BaseURL   string                  `json:"base_url"`
	FetchedAt time.Time               `json:"fetched_at"`
	Rules     map[string]QuantityRule `json:"rules"`
}

func paperRulesFor(baseURL string) *paperRulesEntry {
	sharedPaperRules.Lock()
	defer sharedPaperRules.Unlock()
	e := sharedPaperRules.entries[baseURL]
	if e == nil {
		e = &paperRulesEntry{baseURL: baseURL}
		sharedPaperRules.entries[baseURL] = e
	}
	return e
}

func (s *marketPriceSource) now() time.Time {
	if s != nil && s.nowFn != nil {
		return s.nowFn()
	}
	return time.Now()
}

func (s *marketPriceSource) baseURL() string {
	if s != nil && s.client != nil {
		return s.client.BaseURL
	}
	return ""
}

func (e *paperRulesEntry) refresh(s *marketPriceSource, miss bool) error {
	_, err, _ := e.flight.Do("all", func() (interface{}, error) {
		e.mu.Lock()
		defer e.mu.Unlock()
		now := s.now()
		if !e.diskLoaded {
			e.diskLoaded = true
			e.readDisk(now)
		}
		age := now.Sub(e.fetchedAt)
		usable := e.rules != nil && age >= 0 && age < paperRulesTTL+paperRulesStaleGrace
		if !miss && e.rules != nil && age >= 0 && age < paperRulesTTL {
			return nil, nil
		}
		if !e.lastAttempt.IsZero() && now.Sub(e.lastAttempt) < paperRulesRefreshBackoff {
			if usable {
				return nil, nil
			}
			if e.lastErr != nil {
				return nil, e.lastErr
			}
			return nil, fmt.Errorf("paper exchangeInfo refresh throttled")
		}
		if s == nil || s.client == nil {
			return nil, fmt.Errorf("paper price source client not configured")
		}
		e.lastAttempt = now
		info, fetchErr := s.client.NewExchangeInfoService().Do(context.Background())
		var rules map[string]QuantityRule
		if fetchErr == nil {
			rules, fetchErr = parseExchangeInfoRules(info)
		}
		if fetchErr == nil {
			e.rules, e.fetchedAt, e.lastErr, e.warnedStale = rules, now, nil, false
			e.writeDisk()
			return nil, nil
		}
		e.lastErr = fmt.Errorf("paper exchangeInfo: %w", fetchErr)
		if usable {
			if !e.warnedStale {
				e.warnedStale = true
				logger.Warnf("paper exchangeInfo refresh failed; using rules fetched at %s: %v", e.fetchedAt.Format(time.RFC3339), fetchErr)
			}
			return nil, nil
		}
		return nil, e.lastErr
	})
	return err
}

func parseExchangeInfoRules(info *futures.ExchangeInfo) (map[string]QuantityRule, error) {
	if info == nil || len(info.Symbols) == 0 {
		return nil, fmt.Errorf("empty futures exchangeInfo symbols")
	}
	rules := make(map[string]QuantityRule, len(info.Symbols))
	for _, sym := range info.Symbols {
		if sym.Symbol == "" {
			continue
		}
		r := QuantityRule{MinNotional: 10}
		for _, f := range sym.Filters {
			switch f["filterType"] {
			case "PRICE_FILTER":
				r.TickSize, _ = f["tickSize"].(string)
			case "LOT_SIZE":
				r.StepSize, _ = f["stepSize"].(string)
				minStr, _ := f["minQty"].(string)
				r.MinQty, _ = strconv.ParseFloat(minStr, 64)
				maxStr, _ := f["maxQty"].(string)
				r.MaxQty, _ = strconv.ParseFloat(maxStr, 64)
			case "MIN_NOTIONAL", "NOTIONAL":
				n, _ := f["notional"].(string)
				if n == "" {
					n, _ = f["minNotional"].(string)
				}
				if v, e := strconv.ParseFloat(n, 64); e == nil && v > 0 {
					r.MinNotional = v
				}
			}
		}
		rules[sym.Symbol] = r
	}
	if len(rules) == 0 {
		return nil, fmt.Errorf("no valid symbols in futures exchangeInfo")
	}
	return rules, nil
}

func (e *paperRulesEntry) readDisk(now time.Time) {
	if PaperRulesCachePath == "" {
		return
	}
	data, err := os.ReadFile(PaperRulesCachePath)
	if err != nil {
		return
	}
	var disk paperRulesDisk
	if json.Unmarshal(data, &disk) != nil || disk.Version != paperRulesVersion || disk.BaseURL != e.baseURL || disk.FetchedAt.IsZero() || disk.FetchedAt.After(now) || now.Sub(disk.FetchedAt) >= paperRulesTTL+paperRulesStaleGrace || len(disk.Rules) == 0 {
		return
	}
	e.rules, e.fetchedAt = disk.Rules, disk.FetchedAt
}

func (e *paperRulesEntry) writeDisk() {
	if PaperRulesCachePath == "" || len(e.rules) == 0 || e.fetchedAt.IsZero() {
		return
	}
	if err := writePaperRulesFile(PaperRulesCachePath, paperRulesDisk{
		Version:   paperRulesVersion,
		BaseURL:   e.baseURL,
		FetchedAt: e.fetchedAt,
		Rules:     e.rules,
	}); err != nil {
		logger.Warnf("paper rules cache write failed (%s): %v", PaperRulesCachePath, err)
	}
}

func writePaperRulesFile(path string, disk paperRulesDisk) error {
	data, err := json.Marshal(disk)
	if err != nil {
		return err
	}
	if err := os.MkdirAll(filepath.Dir(path), 0755); err != nil {
		return err
	}
	f, err := os.CreateTemp(filepath.Dir(path), ".paper-rules-*")
	if err != nil {
		return err
	}
	defer os.Remove(f.Name())
	if _, err := f.Write(data); err != nil {
		_ = f.Close()
		return err
	}
	if err := f.Sync(); err != nil {
		_ = f.Close()
		return err
	}
	if err := f.Close(); err != nil {
		return err
	}
	return os.Rename(f.Name(), path)
}
