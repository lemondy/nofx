package msgcenter

import (
	"context"
	"fmt"
	"nofx/logger"
	"nofx/store"
	"regexp"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	"github.com/sirupsen/logrus"
)

const (
	defaultQueueSize    = 512
	defaultScanInterval = 3 * time.Minute
	defaultScanCooldown = 5 * time.Second
	defaultMaxRows      = 2000
	defaultMaxAgeDays   = 30
)

var (
	traderBracketRe = regexp.MustCompile(`\[([^\[\]\n]{2,80})\]`)
	symbolTokenRe   = regexp.MustCompile(`\b([A-Z0-9]{2,15}(?:USDT|USDC|BUSD|BUSDT)|[0-9]{4}\.HK)\b`)
	digitsRe        = regexp.MustCompile(`\d+(?:\.\d+)?`)
)

// Config controls the Message Center background collector and health scanner.
type Config struct {
	DataDir      string        // defaults to "data"
	ScanInterval time.Duration // defaults to 3m
	ScanCooldown time.Duration // min interval between manual scans (default 5s)
	InitialDelay time.Duration // delay before first health scan (default 3s)
	MaxRows      int           // defaults to 2000
	MaxAgeDays   int           // defaults to 30
	DisableLogs  bool          // skip attaching global logger observer (tests)
}

// Service owns the async runtime log collector and periodic health scanner.
type Service struct {
	store  *store.Store
	cfg    Config
	queue  chan store.SystemMessageInput
	stopCh chan struct{}
	doneCh chan struct{}

	mu         sync.Mutex
	started    bool
	stopped    bool
	lastScanAt time.Time
	dropped    atomic.Int64
	traderMap  map[string]traderMeta // name -> {id, userID}
	mapLoaded  time.Time
}

type traderMeta struct {
	ID     string
	UserID string
}

var (
	globalMu      sync.RWMutex
	globalService *Service
)

// Start creates and starts the process-wide Message Center service.
func Start(st *store.Store, cfg Config) *Service {
	if cfg.DataDir == "" {
		cfg.DataDir = "data"
	}
	if cfg.ScanInterval <= 0 {
		cfg.ScanInterval = defaultScanInterval
	}
	if cfg.ScanCooldown <= 0 {
		cfg.ScanCooldown = defaultScanCooldown
	}
	if cfg.InitialDelay <= 0 {
		cfg.InitialDelay = 3 * time.Second
	}
	if cfg.MaxRows <= 0 {
		cfg.MaxRows = defaultMaxRows
	}
	if cfg.MaxAgeDays <= 0 {
		cfg.MaxAgeDays = defaultMaxAgeDays
	}

	svc := &Service{
		store:     st,
		cfg:       cfg,
		queue:     make(chan store.SystemMessageInput, defaultQueueSize),
		stopCh:    make(chan struct{}),
		doneCh:    make(chan struct{}),
		traderMap: map[string]traderMeta{},
	}
	svc.started = true

	globalMu.Lock()
	globalService = svc
	globalMu.Unlock()

	if !cfg.DisableLogs {
		logger.SetLogObserver(svc.observeLog)
	}
	go svc.runLoop()
	return svc
}

// Global returns the active Message Center service, if started.
func Global() *Service {
	globalMu.RLock()
	defer globalMu.RUnlock()
	return globalService
}

// Record enqueues an explicit structured message if the global service is active.
func Record(in store.SystemMessageInput) {
	if svc := Global(); svc != nil {
		svc.Enqueue(in)
	}
}

// Stop detaches the logger observer and flushes pending events.
func (s *Service) Stop() {
	s.mu.Lock()
	if !s.started || s.stopped {
		s.mu.Unlock()
		return
	}
	s.stopped = true
	s.mu.Unlock()

	if !s.cfg.DisableLogs {
		logger.SetLogObserver(nil)
	}
	close(s.stopCh)
	<-s.doneCh

	globalMu.Lock()
	if globalService == s {
		globalService = nil
	}
	globalMu.Unlock()
}

// Enqueue submits an event without blocking the caller.
func (s *Service) Enqueue(in store.SystemMessageInput) {
	if in.OccurredAt.IsZero() {
		in.OccurredAt = time.Now().UTC()
	}
	if in.Origin == "" {
		in.Origin = store.MsgOriginExplicit
	}
	select {
	case s.queue <- in:
	default:
		s.dropped.Add(1)
	}
}

// Dropped returns the count of events dropped due to a full async queue.
func (s *Service) Dropped() int64 { return s.dropped.Load() }

// LastScanAt returns the completion timestamp of the latest health scan.
func (s *Service) LastScanAt() time.Time {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.lastScanAt
}

// ScanNow runs a health scan immediately unless within ScanCooldown.
func (s *Service) ScanNow(ctx context.Context, force bool) (time.Time, int, error) {
	s.mu.Lock()
	if !force && !s.lastScanAt.IsZero() && time.Since(s.lastScanAt) < s.cfg.ScanCooldown {
		t := s.lastScanAt
		s.mu.Unlock()
		return t, 0, nil
	}
	s.mu.Unlock()

	n, err := s.runHealthScan(ctx, time.Now().UTC())
	now := time.Now().UTC()
	s.mu.Lock()
	s.lastScanAt = now
	s.mu.Unlock()
	return now, n, err
}

func (s *Service) observeLog(level logrus.Level, caller, message string) {
	// Never recurse on our own package or store writes.
	if strings.HasPrefix(caller, "msgcenter/") || strings.Contains(caller, "system_message") {
		return
	}
	in, ok := ClassifyLog(level, caller, message)
	if !ok {
		return
	}
	if in.TraderName != "" {
		if meta, hit := s.lookupTraderMeta(in.TraderName); hit {
			in.TraderID = meta.ID
			in.UserID = meta.UserID
		}
	}
	in.Origin = store.MsgOriginRuntime
	in.OccurredAt = time.Now().UTC()
	select {
	case s.queue <- in:
	default:
		s.dropped.Add(1)
	}
}

func (s *Service) lookupTraderMeta(name string) (traderMeta, bool) {
	s.mu.Lock()
	fresh := time.Since(s.mapLoaded) < 2*time.Minute
	if fresh {
		meta, ok := s.traderMap[name]
		s.mu.Unlock()
		return meta, ok
	}
	s.mu.Unlock()

	traders, err := s.store.Trader().ListAll()
	if err != nil {
		return traderMeta{}, false
	}
	next := make(map[string]traderMeta, len(traders))
	for _, t := range traders {
		if t.Name != "" {
			next[t.Name] = traderMeta{ID: t.ID, UserID: t.UserID}
		}
	}
	s.mu.Lock()
	s.traderMap = next
	s.mapLoaded = time.Now()
	meta, ok := s.traderMap[name]
	s.mu.Unlock()
	return meta, ok
}

func (s *Service) runLoop() {
	defer close(s.doneCh)
	initialTimer := time.NewTimer(s.cfg.InitialDelay)
	defer initialTimer.Stop()
	scanTicker := time.NewTicker(s.cfg.ScanInterval)
	defer scanTicker.Stop()
	pruneTicker := time.NewTicker(time.Hour)
	defer pruneTicker.Stop()

	flush := func(in store.SystemMessageInput) {
		_, _ = s.store.SystemMessage().Upsert(in)
	}

	for {
		select {
		case <-s.stopCh:
			for {
				select {
				case in := <-s.queue:
					flush(in)
				default:
					return
				}
			}
		case in := <-s.queue:
			flush(in)
		case <-initialTimer.C:
			_, _, _ = s.ScanNow(context.Background(), true)
			_ = s.store.SystemMessage().Prune(s.cfg.MaxRows, s.cfg.MaxAgeDays)
		case <-scanTicker.C:
			_, _, _ = s.ScanNow(context.Background(), true)
		case <-pruneTicker.C:
			_ = s.store.SystemMessage().Prune(s.cfg.MaxRows, s.cfg.MaxAgeDays)
		}
	}
}

// ClassifyLog inspects a sanitized log line and decides whether it belongs in
// the Message Center, along with its normalized category, severity, title,
// symbol/trader tags, and dedupe key.
func ClassifyLog(level logrus.Level, caller, message string) (store.SystemMessageInput, bool) {
	msg := strings.TrimSpace(message)
	if msg == "" {
		return store.SystemMessageInput{}, false
	}
	lower := strings.ToLower(msg)

	// Skip normal strategy-side liquidity filters and benign info logs.
	if strings.Contains(lower, "oi value too low") && strings.Contains(lower, "skipping coin") {
		return store.SystemMessageInput{}, false
	}

	traderName := extractTraderName(msg)
	symbol := extractSymbol(msg)

	// Aggregate CoinAnk->Binance fallbacks into one single info row so they
	// remain inspectable without flooding the list or raising the alert badge.
	if strings.Contains(lower, "coinank unavailable") && strings.Contains(lower, "binance direct fallback") {
		return store.SystemMessageInput{
			DedupeKey: "runtime:coinank_fallback",
			Category:  store.MsgCategoryMarketSource,
			Severity:  store.MsgSeverityInfo,
			Title:     "CoinAnk 行情异常，已自动回退 Binance",
			Message:   "部分 K 线从 CoinAnk 获取失败，系统已自动回退至 Binance 直连。",
			Detail:    msg,
			Source:    caller,
			Symbol:    symbol,
		}, true
	}

	// Empty Yahoo data_through from stockengine scan (e.g. BRKBBUSDT).
	if strings.Contains(lower, "data_through= ") && strings.Contains(lower, "source=yahoo") {
		symKey := symbol
		if symKey == "" {
			symKey = "unknown"
		}
		return store.SystemMessageInput{
			DedupeKey: "runtime:yahoo_empty_data_through:" + symKey,
			Category:  store.MsgCategoryDataAnomaly,
			Severity:  store.MsgSeverityWarning,
			Title:     fmt.Sprintf("美股扫描数据缺失：%s", symKey),
			Message:   fmt.Sprintf("Yahoo 扫描 %s 返回空的 data_through 日期，可能存在代码映射或上游数据缺口。", symKey),
			Detail:    msg,
			Source:    caller,
			Symbol:    symbol,
		}, true
	}

	// Specific high-signal INFO-level warnings Qora logs with ⚠️ / ❌.
	switch {
	case strings.Contains(lower, "insufficient timestamped price history"):
		key := "runtime:insufficient_price_history:" + symbolOrUnknown(symbol)
		return store.SystemMessageInput{
			DedupeKey:  key,
			Category:   store.MsgCategoryTraderData,
			Severity:   store.MsgSeverityWarning,
			Title:      withSymbolTitle("K 线历史数据不足", symbol),
			Message:    "交易员获取滚动涨跌幅时返回时间戳价格历史不足。",
			Detail:     msg,
			Source:     caller,
			TraderName: traderName,
			Symbol:     symbol,
		}, true

	case strings.Contains(lower, "fundingrate api returned status 403") || strings.Contains(lower, "空头资金费结算失败") || (strings.Contains(lower, "paper funding") && (strings.Contains(lower, "failed") || strings.Contains(lower, "403") || strings.Contains(lower, "error"))):
		code := "err"
		if strings.Contains(lower, "403") {
			code = "403"
		} else if strings.Contains(lower, "429") {
			code = "429"
		}
		key := "runtime:funding:" + code + ":" + keyPart(traderName, symbol)
		return store.SystemMessageInput{
			DedupeKey:  key,
			Category:   store.MsgCategoryFunding,
			Severity:   store.MsgSeverityError,
			Title:      withSymbolTitle(fmt.Sprintf("资金费率拉取失败 (%s)", code), symbol),
			Message:    "拉取 Binance /fapi/v1/fundingRate 历史资金费率失败，系统将按退避策略重试。",
			Detail:     msg,
			Source:     caller,
			TraderName: traderName,
			Symbol:     symbol,
		}, true

	case strings.Contains(lower, "failed to get ai500 coins") || strings.Contains(lower, "vergex returned status"):
		return store.SystemMessageInput{
			DedupeKey: "runtime:market_source:vergex_ai500",
			Category:  store.MsgCategoryMarketSource,
			Severity:  store.MsgSeverityWarning,
			Title:     "AI500 榜单（Vergex）获取失败",
			Message:   "调用 Vergex AI500 趋势榜单接口失败，请留意是否为重启预热或上游限流。",
			Detail:    msg,
			Source:    caller,
			Symbol:    symbol,
		}, true

	case strings.Contains(lower, "failed to fetch quantitative data"):
		return store.SystemMessageInput{
			DedupeKey:  "runtime:quant_data_fetch:" + symbolOrUnknown(symbol),
			Category:   store.MsgCategoryTraderData,
			Severity:   store.MsgSeverityWarning,
			Title:      withSymbolTitle("量化快照数据获取失败", symbol),
			Message:    "构建标的量化快照（涨跌幅/OI/价格）时发生异常。",
			Detail:     msg,
			Source:     caller,
			TraderName: traderName,
			Symbol:     symbol,
		}, true

	case strings.Contains(lower, "extreme price stability"):
		return store.SystemMessageInput{
			DedupeKey: "runtime:extreme_price_stability:" + symbolOrUnknown(symbol),
			Category:  store.MsgCategoryDataAnomaly,
			Severity:  store.MsgSeverityWarning,
			Title:     withSymbolTitle("行情价格连续无波动", symbol),
			Message:   "连续多根 K 线价格完全无波动，请确认是否为休市、低流动性或源端异常。",
			Detail:    msg,
			Source:    caller,
			Symbol:    symbol,
		}, true

	case strings.Contains(lower, "ai call failed") || strings.Contains(lower, "operation timed out") || (strings.Contains(lower, "llm") && strings.Contains(lower, "timeout")):
		return store.SystemMessageInput{
			DedupeKey:  "runtime:ai_call:" + keyPart(traderName, normalizeKeyText(msg)),
			Category:   store.MsgCategoryAICall,
			Severity:   store.MsgSeverityError,
			Title:      withTraderTitle("AI 模型调用失败 / 超时", traderName),
			Message:    "交易员调用大语言模型决策接口失败，请检查模型 endpoint 与网络连通性。",
			Detail:     msg,
			Source:     caller,
			TraderName: traderName,
			Symbol:     symbol,
		}, true

	case strings.Contains(lower, "美股实盘标的映射失败") || strings.Contains(lower, "risk halt") || strings.Contains(lower, "熔断"):
		return store.SystemMessageInput{
			DedupeKey:  "runtime:risk_halt:" + keyPart(traderName, normalizeKeyText(msg)),
			Category:   store.MsgCategoryRiskHalt,
			Severity:   store.MsgSeverityCritical,
			Title:      withTraderTitle("风控熔断 / 实盘映射异常", traderName),
			Message:    msg,
			Detail:     msg,
			Source:     caller,
			TraderName: traderName,
			Symbol:     symbol,
		}, true
	}

	// Only accept remaining events when severity is Warn or worse.
	if level > logrus.WarnLevel {
		return store.SystemMessageInput{}, false
	}

	sev := store.MsgSeverityWarning
	if level <= logrus.ErrorLevel {
		sev = store.MsgSeverityError
	}
	cat := store.MsgCategorySystem
	switch {
	case containsAnyLower(lower, "funding", "资金费"):
		cat = store.MsgCategoryFunding
	case containsAnyLower(lower, "kline", "price", "quote", "yahoo", "bstock", "oi ", "orderbook", "数据", "unavailable", "stale"):
		cat = store.MsgCategoryTraderData
	case containsAnyLower(lower, "ai ", "llm", "model", "completion", "timeout", "timed out"):
		cat = store.MsgCategoryAICall
	case containsAnyLower(lower, "halt", "breaker", "熔断", "止损"):
		cat = store.MsgCategoryRiskHalt
	case containsAnyLower(lower, "vergex", "coinank", "openbb"):
		cat = store.MsgCategoryMarketSource
	}

	title := cleanTitle(msg, traderName, symbol)
	dedupe := fmt.Sprintf("runtime:%s:%s:%s", cat, caller, normalizeKeyText(msg))
	if traderName != "" {
		dedupe = fmt.Sprintf("runtime:%s:%s:%s", cat, traderName, normalizeKeyText(msg))
	}

	return store.SystemMessageInput{
		DedupeKey:  dedupe,
		Category:   cat,
		Severity:   sev,
		Title:      title,
		Message:    msg,
		Detail:     msg,
		Source:     caller,
		TraderName: traderName,
		Symbol:     symbol,
	}, true
}

func extractTraderName(msg string) string {
	matches := traderBracketRe.FindAllStringSubmatch(msg, 4)
	for _, m := range matches {
		candidate := strings.TrimSpace(m[1])
		switch strings.ToUpper(candidate) {
		case "INFO", "WARN", "ERRO", "ERROR", "DEBU", "DEBUG", "PAPER", "LIVE", "MCP":
			continue
		}
		if candidate != "" {
			return candidate
		}
	}
	return ""
}

func extractSymbol(msg string) string {
	m := symbolTokenRe.FindStringSubmatch(strings.ToUpper(msg))
	if len(m) >= 2 {
		return m[1]
	}
	return ""
}

func symbolOrUnknown(sym string) string {
	if sym == "" {
		return "unknown"
	}
	return sym
}

func keyPart(a, b string) string {
	if a != "" && b != "" {
		return a + ":" + b
	}
	if a != "" {
		return a
	}
	if b != "" {
		return b
	}
	return "global"
}

func withSymbolTitle(base, sym string) string {
	if sym != "" {
		return base + "：" + sym
	}
	return base
}

func withTraderTitle(base, trader string) string {
	if trader != "" {
		return fmt.Sprintf("[%s] %s", trader, base)
	}
	return base
}

func normalizeKeyText(s string) string {
	clean := strings.ToLower(strings.TrimSpace(s))
	clean = digitsRe.ReplaceAllString(clean, "#")
	r := []rune(clean)
	if len(r) > 80 {
		clean = string(r[:80])
	}
	return clean
}

func cleanTitle(msg, traderName, symbol string) string {
	s := strings.TrimSpace(msg)
	for _, prefix := range []string{"⚠️", "❌", "🇺🇸", "📊", "🔭", "📐", "🔁", "⏳"} {
		s = strings.TrimSpace(strings.TrimPrefix(s, prefix))
	}
	r := []rune(s)
	if len(r) > 72 {
		s = string(r[:72]) + "…"
	}
	if s == "" {
		return withSymbolTitle(withTraderTitle("系统告警", traderName), symbol)
	}
	return s
}

func containsAnyLower(s string, subs ...string) bool {
	for _, sub := range subs {
		if strings.Contains(s, sub) {
			return true
		}
	}
	return false
}
