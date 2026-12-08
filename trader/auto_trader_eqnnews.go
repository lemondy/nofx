package trader

import (
	"fmt"
	"strings"
	"time"

	"nofx/logger"
	"nofx/market"
	"nofx/market/usstock"
	"nofx/provider/eqnnews"
)

const eqnNewsSymbolDedupWindow = 15 * time.Minute

type eventTriggerSignal struct {
	Reason string
}

func (at *AutoTrader) eventClock() time.Time {
	if at.eventNow != nil {
		return at.eventNow()
	}
	if at.stockNow != nil {
		return at.stockNow()
	}
	return time.Now()
}

func (at *AutoTrader) ensureEventTriggerCh() chan eventTriggerSignal {
	at.eventTriggerMu.Lock()
	defer at.eventTriggerMu.Unlock()
	if at.eventTriggerCh == nil {
		at.eventTriggerCh = make(chan eventTriggerSignal, 1)
	}
	return at.eventTriggerCh
}

func (at *AutoTrader) isRunningSafe() bool {
	at.isRunningMutex.RLock()
	running := at.isRunning
	at.isRunningMutex.RUnlock()
	return running
}

// UsesEqnNewsFeed reports whether this running trader consumes EquationNews
// either as a candidate coin source or as an event-driven cycle trigger.
func (at *AutoTrader) UsesEqnNewsFeed() bool {
	if at == nil || !at.isRunningSafe() || at.IsFactorQuantStrategy() {
		return false
	}
	cfg := at.config.StrategyConfig
	if cfg == nil || cfg.StrategyType == "grid_trading" {
		return false
	}
	if at.IsStockStrategy() {
		return cfg.StockConfig != nil && cfg.StockConfig.EqnNewsTriggerEnabled
	}
	return cfg.CoinSource.HasEqnNewsSource()
}

// TriggerEqnNewsCycle evaluates newly ingested EquationNews signals against
// this trader's configuration, applies trader-level cooldown and 15-minute
// per-symbol deduplication, and coalesces a wakeup onto eventTriggerCh.
func (at *AutoTrader) TriggerEqnNewsCycle(events []eqnnews.SignalEvent) bool {
	if len(events) == 0 || !at.isRunningSafe() || at.IsFactorQuantStrategy() {
		return false
	}
	cfg := at.config.StrategyConfig
	if cfg == nil || cfg.StrategyType == "grid_trading" {
		return false
	}

	now := at.eventClock()
	var (
		cooldown    time.Duration
		matchedSyms []string
		matchedDesc []string
	)

	if at.IsStockStrategy() {
		sc := cfg.StockConfig
		if sc == nil || !sc.EqnNewsTriggerEnabled {
			return false
		}
		sess := usstock.SessionAt(now)
		if sess == usstock.SessionClosed || (sess == usstock.SessionOvernight && !sc.AllowOvernight() && !at.hasStockHoldings()) {
			return false
		}
		cooldown = sc.EffectiveEqnNewsTriggerCooldown()
		allowed := make(map[string]bool, len(sc.Symbols))
		for _, s := range sc.Symbols {
			if norm := strings.ToUpper(strings.TrimSpace(s)); norm != "" {
				allowed[norm] = true
			}
		}
		excluded := make(map[string]bool, len(sc.ScanExclude))
		for _, s := range sc.ScanExclude {
			if norm := strings.ToUpper(strings.TrimSpace(s)); norm != "" {
				excluded[norm] = true
			}
		}
		scanMode := sc.IsScanMode()

		for _, ev := range events {
			if ev.Market != eqnnews.MarketUSStock {
				continue
			}
			ticker := strings.ToUpper(strings.TrimSpace(ev.Symbol))
			if ticker == "" {
				continue
			}
			bStock := ticker + "BUSDT"
			if excluded[bStock] || excluded[ticker] {
				continue
			}
			if !scanMode && len(allowed) > 0 && !allowed[bStock] && !allowed[ticker] {
				continue
			}
			matchedSyms = append(matchedSyms, bStock)
			matchedDesc = append(matchedDesc, ticker)
		}
	} else {
		cs := &cfg.CoinSource
		if !cs.HasEqnNewsSource() || !cs.EqnNewsTriggerEnabled {
			return false
		}
		cooldown = cs.EffectiveEqnNewsTriggerCooldown()

		wantCh := make(map[string]bool, 4)
		for _, ch := range cs.EffectiveEqnNewsChannels() {
			wantCh[strings.ToLower(strings.TrimSpace(ch))] = true
		}
		excluded := make(map[string]bool, len(cs.ExcludedCoins))
		for _, ex := range cs.ExcludedCoins {
			if norm := market.Normalize(ex); norm != "" {
				excluded[norm] = true
			}
		}

		for _, ev := range events {
			if ev.Market != eqnnews.MarketCrypto || !hasAnySignalChannel(ev.Channels, wantCh) {
				continue
			}
			sym := market.Normalize(ev.Symbol)
			if sym == "" || sym == "USDT" || excluded[sym] {
				continue
			}
			matchedSyms = append(matchedSyms, sym)
			matchedDesc = append(matchedDesc, sym)
		}
	}

	if len(matchedSyms) == 0 {
		return false
	}

	at.eventTriggerMu.Lock()
	if !at.lastEventTriggerAt.IsZero() && now.Sub(at.lastEventTriggerAt) < cooldown {
		at.eventTriggerMu.Unlock()
		return false
	}
	if at.lastEventSymbolAt == nil {
		at.lastEventSymbolAt = make(map[string]time.Time)
	}
	for k, ts := range at.lastEventSymbolAt {
		if now.Sub(ts) > 24*time.Hour {
			delete(at.lastEventSymbolAt, k)
		}
	}

	var freshSyms []string
	var freshDesc []string
	seen := make(map[string]bool, len(matchedSyms))
	for i, sym := range matchedSyms {
		if seen[sym] {
			continue
		}
		seen[sym] = true
		if lastAt, ok := at.lastEventSymbolAt[sym]; ok && now.Sub(lastAt) < eqnNewsSymbolDedupWindow {
			continue
		}
		freshSyms = append(freshSyms, sym)
		freshDesc = append(freshDesc, matchedDesc[i])
	}
	if len(freshSyms) == 0 {
		at.eventTriggerMu.Unlock()
		return false
	}
	if at.eventTriggerCh == nil {
		at.eventTriggerCh = make(chan eventTriggerSignal, 1)
	}
	reason := fmt.Sprintf("eqn_news(%s)", strings.Join(freshDesc, ","))
	select {
	case at.eventTriggerCh <- eventTriggerSignal{Reason: reason}:
		at.lastEventTriggerAt = now
		for _, sym := range freshSyms {
			at.lastEventSymbolAt[sym] = now
		}
		at.eventTriggerMu.Unlock()
		logger.Infof("⚡ [%s] Queued EquationNews wakeup: %s", at.name, reason)
		return true
	default:
		at.eventTriggerMu.Unlock()
		return false
	}
}

func hasAnySignalChannel(evChannels []string, want map[string]bool) bool {
	for _, ch := range evChannels {
		if want[strings.ToLower(strings.TrimSpace(ch))] {
			return true
		}
	}
	return false
}
