// Package eqnnews polls EquationNews (https://eqn.news/api) and delivers
// new headlines (including optional AI summaries/overviews) to Telegram.
package eqnnews

import (
	"context"
	"encoding/json"
	"fmt"
	"html"
	"io"
	"net/http"
	"net/url"
	"os"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"

	"nofx/logger"
	"nofx/security"
	"nofx/store"
	notify "nofx/telegram/notify"
)

const (
	defaultBaseURL          = "https://api.eqn.news/public/v1"
	defaultPollInterval     = 15 * time.Second
	minPollInterval         = 5 * time.Second
	maxRetryBackoff         = 2 * time.Minute
	maxBodyBytes            = 4 << 20
	maxCatchupPerPoll       = 10
	systemConfigLastNo      = "eqn_news_last_no"
	systemConfigEnabled     = "eqn_news_enabled"
	systemConfigChannels    = "eqn_news_channels"
	systemConfigPollSeconds = "eqn_news_poll_seconds"
	systemConfigIncludeAI   = "eqn_news_include_ai"
	defaultFetchLimit       = 30
	multiChannelLimit       = 50
)

// ChannelOption describes one public EquationNews channel for UI configuration.
type ChannelOption struct {
	Key     string `json:"key"`
	LabelZh string `json:"label_zh"`
	LabelEn string `json:"label_en"`
}

var AvailableChannels = []ChannelOption{
	{Key: "main", LabelZh: "方程式新闻", LabelEn: "EquationNews"},
	{Key: "tradfi", LabelZh: "方程式财经", LabelEn: "Equation TradFi"},
	{Key: "binance", LabelZh: "币安公告", LabelEn: "Binance Monitor"},
	{Key: "major", LabelZh: "重大行情", LabelEn: "Crypto Big Moves"},
	{Key: "tfmoves", LabelZh: "美股异动", LabelEn: "US Stock Big Moves"},
	{Key: "pricechange", LabelZh: "价格异动", LabelEn: "Price Moves"},
	{Key: "oi", LabelZh: "OI异动", LabelEn: "OI & Price Moves"},
	{Key: "korea", LabelZh: "韩所监控", LabelEn: "Korean Exchanges"},
	{Key: "alpha", LabelZh: "币安Alpha", LabelEn: "Binance Alpha"},
	{Key: "cz", LabelZh: "CZ&何一", LabelEn: "CZ & Yi He Watch"},
	{Key: "elon", LabelZh: "马斯克", LabelEn: "Elon Musk Tweets"},
	{Key: "hl", LabelZh: "Hyperliquid", LabelEn: "Hyperliquid"},
	{Key: "tier2", LabelZh: "二线交易所", LabelEn: "Tier-2 Exchanges"},
	{Key: "tier3", LabelZh: "三线交易所", LabelEn: "Tier-3 Exchanges"},
	{Key: "earn", LabelZh: "理财提醒", LabelEn: "Earn Alerts"},
}

var channelLabels = func() map[string]string {
	m := make(map[string]string, len(AvailableChannels))
	for _, ch := range AvailableChannels {
		m[ch.Key] = ch.LabelZh
	}
	return m
}()

// Config is the user-editable EquationNews Telegram alert configuration.
type Config struct {
	Enabled     bool   `json:"enabled"`
	Channels    string `json:"channels"`
	PollSeconds int    `json:"poll_seconds"`
	IncludeAI   bool   `json:"include_ai"`
}

// Status combines persisted/effective config with live poller telemetry.
type Status struct {
	Config
	Running           bool            `json:"running"`
	LastNo            int64           `json:"last_no"`
	LastPollAt        string          `json:"last_poll_at,omitempty"`
	LastPushAt        string          `json:"last_push_at,omitempty"`
	LastError         string          `json:"last_error,omitempty"`
	PushedCount       int64           `json:"pushed_count"`
	AvailableChannels []ChannelOption `json:"available_channels"`
}

type newsResponse struct {
	Items      []NewsItem `json:"items"`
	NextCursor string     `json:"next_cursor"`
}

// NewsItem models one story from GET /public/v1/news.
type NewsItem struct {
	No        int64      `json:"no"`
	Time      string     `json:"time"`
	Channels  []string   `json:"channels"`
	Source    string     `json:"source"`
	Zh        string     `json:"zh"`
	En        string     `json:"en"`
	Coins     []string   `json:"coins"`
	URL       string     `json:"url"`
	SourceURL string     `json:"source_url"`
	AI        *AIContent `json:"ai"`
}

type AIContent struct {
	Summary  *AISummary  `json:"summary"`
	Overview *AIOverview `json:"overview"`
}

type AISummary struct {
	Type   string          `json:"type"`
	Points []BilingualText `json:"points"`
}

type BilingualText struct {
	Zh string `json:"zh"`
	En string `json:"en"`
}

type AIOverview struct {
	Status string        `json:"status"`
	Zh     *OverviewBody `json:"zh"`
	En     *OverviewBody `json:"en"`
}

type OverviewBody struct {
	Paragraphs []OverviewParagraph `json:"paragraphs"`
	Changes    string              `json:"changes"`
}

type OverviewParagraph struct {
	Text string `json:"text"`
}

type cursorStore interface {
	GetSystemConfig(key string) (string, error)
	SetSystemConfig(key, value string) error
}

var (
	activeMu     sync.RWMutex
	activePoller *Poller
)

// Poller polls EquationNews REST API with ETag caching and sends unseen items to Telegram.
type Poller struct {
	mu           sync.Mutex
	baseURL      string
	httpClient   *http.Client
	store        cursorStore
	enabled      bool
	channelsRaw  string
	channelSet   map[string]bool // nil = all channels
	singleChan   string
	pollInterval time.Duration
	includeAI    bool
	deliver      func(title, body string)
	reloadCh     chan struct{}

	etag        string
	lastNo      int64
	initialized bool
	running     bool
	lastPollAt  time.Time
	lastPushAt  time.Time
	lastError   string
	pushedCount int64
}

// Start launches the background EquationNews poller with DB-backed live configuration.
func Start(ctx context.Context, st *store.Store) {
	cfg := loadConfig(st)
	p := newPoller(defaultBaseURL, security.SafeHTTPClient(15*time.Second), st, cfg, notify.NotifyNews)
	activeMu.Lock()
	activePoller = p
	activeMu.Unlock()

	if cfg.Enabled {
		logger.Infof("📰 EquationNews Telegram relay started (channels=%s, interval=%s, include_ai=%v)",
			cfg.Channels, time.Duration(cfg.PollSeconds)*time.Second, cfg.IncludeAI)
	} else {
		logger.Info("📰 EquationNews Telegram relay initialized in paused state (can be enabled in Settings → Telegram)")
	}
	p.run(ctx)
}

// GetStatus returns current EquationNews configuration and runtime telemetry.
func GetStatus(st *store.Store) Status {
	cfg := loadConfig(st)
	lastNo := readLastNo(st)

	activeMu.RLock()
	p := activePoller
	activeMu.RUnlock()

	out := Status{
		Config:            cfg,
		LastNo:            lastNo,
		AvailableChannels: AvailableChannels,
	}
	if p != nil {
		p.mu.Lock()
		out.Running = p.running
		if p.lastNo > out.LastNo {
			out.LastNo = p.lastNo
		}
		if !p.lastPollAt.IsZero() {
			out.LastPollAt = p.lastPollAt.Format(time.RFC3339)
		}
		if !p.lastPushAt.IsZero() {
			out.LastPushAt = p.lastPushAt.Format(time.RFC3339)
		}
		out.LastError = p.lastError
		out.PushedCount = p.pushedCount
		p.mu.Unlock()
	}
	return out
}

// UpdateConfig validates, persists, and hot-reloads the EquationNews relay configuration.
func UpdateConfig(st *store.Store, cfg Config) (Status, error) {
	norm := normalizeConfig(cfg)
	if st != nil {
		if err := saveConfig(st, norm); err != nil {
			return Status{}, err
		}
	}
	activeMu.RLock()
	p := activePoller
	activeMu.RUnlock()
	if p != nil {
		p.applyConfig(norm)
	}
	logger.Infof("📰 EquationNews config updated (enabled=%v, channels=%s, interval=%ds, include_ai=%v)",
		norm.Enabled, norm.Channels, norm.PollSeconds, norm.IncludeAI)
	return GetStatus(st), nil
}

// SendTest fetches the latest matching EquationNews headline and delivers it to Telegram immediately.
func SendTest(ctx context.Context, st *store.Store) (int64, error) {
	if st == nil {
		return 0, fmt.Errorf("store unavailable")
	}
	tgCfg, err := st.TelegramConfig().Get()
	if err != nil || tgCfg.BotToken == "" {
		return 0, fmt.Errorf("请先配置 Telegram Bot Token")
	}
	chatID, err := st.TelegramConfig().GetBoundChatID()
	if err != nil || chatID == 0 {
		return 0, fmt.Errorf("请先完成 Telegram 账号绑定（/start）")
	}

	cfg := loadConfig(st)
	p := newPoller(defaultBaseURL, security.SafeHTTPClient(10*time.Second), nil, cfg, notify.NotifyNews)
	if ctx == nil {
		var cancel context.CancelFunc
		ctx, cancel = context.WithTimeout(context.Background(), 12*time.Second)
		defer cancel()
	}

	req, err := http.NewRequestWithContext(ctx, http.MethodGet, p.endpointURL(), nil)
	if err != nil {
		return 0, err
	}
	req.Header.Set("Accept", "application/json")
	resp, err := p.httpClient.Do(req)
	if err != nil {
		return 0, fmt.Errorf("请求 eqn.news 失败: %w", err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return 0, fmt.Errorf("eqn.news 返回状态码 %d", resp.StatusCode)
	}
	body, err := io.ReadAll(io.LimitReader(resp.Body, maxBodyBytes+1))
	if err != nil {
		return 0, err
	}
	var parsed newsResponse
	if err := json.Unmarshal(body, &parsed); err != nil {
		return 0, fmt.Errorf("解析 eqn.news 返回失败: %w", err)
	}

	var chosen *NewsItem
	for i := range parsed.Items {
		if p.matchesChannel(parsed.Items[i].Channels) {
			chosen = &parsed.Items[i]
			break
		}
	}
	if chosen == nil {
		return 0, fmt.Errorf("当前订阅频道暂无可预览快讯")
	}

	title, msg := formatTelegramNews(*chosen, cfg.IncludeAI)
	notify.NotifyNews(title+" [测试]", msg)
	return chosen.No, nil
}

func defaultConfig() Config {
	channels := strings.TrimSpace(os.Getenv("EQN_NEWS_CHANNELS"))
	if channels == "" {
		channels = "all"
	}
	interval := parsePollInterval(os.Getenv("EQN_NEWS_POLL_INTERVAL"))
	return Config{
		Enabled:     !isDisabled(os.Getenv("EQN_NEWS_ENABLED")),
		Channels:    normalizeChannelsString(channels),
		PollSeconds: int(interval / time.Second),
		IncludeAI:   true,
	}
}

func loadConfig(st cursorStore) Config {
	cfg := defaultConfig()
	if st == nil {
		return normalizeConfig(cfg)
	}
	if v, err := st.GetSystemConfig(systemConfigEnabled); err == nil && strings.TrimSpace(v) != "" {
		cfg.Enabled = !isDisabled(v)
	}
	if v, err := st.GetSystemConfig(systemConfigChannels); err == nil && strings.TrimSpace(v) != "" {
		cfg.Channels = v
	}
	if v, err := st.GetSystemConfig(systemConfigPollSeconds); err == nil && strings.TrimSpace(v) != "" {
		if secs, convErr := strconv.Atoi(strings.TrimSpace(v)); convErr == nil && secs > 0 {
			cfg.PollSeconds = secs
		}
	}
	if v, err := st.GetSystemConfig(systemConfigIncludeAI); err == nil && strings.TrimSpace(v) != "" {
		cfg.IncludeAI = !isDisabled(v)
	}
	return normalizeConfig(cfg)
}

func saveConfig(st cursorStore, cfg Config) error {
	pairs := [][2]string{
		{systemConfigEnabled, strconv.FormatBool(cfg.Enabled)},
		{systemConfigChannels, cfg.Channels},
		{systemConfigPollSeconds, strconv.Itoa(cfg.PollSeconds)},
		{systemConfigIncludeAI, strconv.FormatBool(cfg.IncludeAI)},
	}
	for _, kv := range pairs {
		if err := st.SetSystemConfig(kv[0], kv[1]); err != nil {
			return err
		}
	}
	return nil
}

func normalizeConfig(cfg Config) Config {
	if cfg.PollSeconds < int(minPollInterval/time.Second) {
		cfg.PollSeconds = int(minPollInterval / time.Second)
	}
	if cfg.PollSeconds > 3600 {
		cfg.PollSeconds = 3600
	}
	cfg.Channels = normalizeChannelsString(cfg.Channels)
	return cfg
}

func normalizeChannelsString(raw string) string {
	norm := strings.ToLower(strings.TrimSpace(raw))
	if norm == "" || norm == "all" || norm == "*" {
		return "all"
	}
	seen := make(map[string]bool)
	ordered := make([]string, 0)
	for _, part := range strings.Split(norm, ",") {
		ch := strings.TrimSpace(part)
		if ch == "" {
			continue
		}
		if ch == "all" || ch == "*" {
			return "all"
		}
		if _, known := channelLabels[ch]; !known {
			continue
		}
		if !seen[ch] {
			seen[ch] = true
			ordered = append(ordered, ch)
		}
	}
	if len(ordered) == 0 {
		return "all"
	}
	return strings.Join(ordered, ",")
}

func newPoller(baseURL string, client *http.Client, st cursorStore, cfg Config, deliver func(title, body string)) *Poller {
	cfg = normalizeConfig(cfg)
	if deliver == nil {
		deliver = notify.NotifyNews
	}
	p := &Poller{
		baseURL:      strings.TrimRight(baseURL, "/"),
		httpClient:   client,
		store:        st,
		enabled:      cfg.Enabled,
		channelsRaw:  cfg.Channels,
		pollInterval: time.Duration(cfg.PollSeconds) * time.Second,
		includeAI:    cfg.IncludeAI,
		deliver:      deliver,
		reloadCh:     make(chan struct{}, 1),
	}
	p.configureChannelsLocked(cfg.Channels)
	p.loadCursor()
	return p
}

func (p *Poller) applyConfig(cfg Config) {
	cfg = normalizeConfig(cfg)
	p.mu.Lock()
	urlBefore := p.endpointURL()
	p.enabled = cfg.Enabled
	p.channelsRaw = cfg.Channels
	p.pollInterval = time.Duration(cfg.PollSeconds) * time.Second
	p.includeAI = cfg.IncludeAI
	p.configureChannelsLocked(cfg.Channels)
	if p.endpointURL() != urlBefore {
		p.etag = ""
	}
	if !cfg.Enabled {
		p.running = false
	}
	ch := p.reloadCh
	p.mu.Unlock()

	if ch != nil {
		select {
		case ch <- struct{}{}:
		default:
		}
	}
}

func (p *Poller) configureChannelsLocked(raw string) {
	norm := normalizeChannelsString(raw)
	p.channelsRaw = norm
	if norm == "all" {
		p.channelSet = nil
		p.singleChan = ""
		return
	}
	set := make(map[string]bool)
	for _, part := range strings.Split(norm, ",") {
		if ch := strings.TrimSpace(part); ch != "" {
			set[ch] = true
		}
	}
	p.channelSet = set
	p.singleChan = ""
	if len(set) == 1 {
		for ch := range set {
			p.singleChan = ch
		}
	}
}

func readLastNo(st cursorStore) int64 {
	if st == nil {
		return 0
	}
	val, err := st.GetSystemConfig(systemConfigLastNo)
	if err != nil || strings.TrimSpace(val) == "" {
		return 0
	}
	no, err := strconv.ParseInt(strings.TrimSpace(val), 10, 64)
	if err != nil || no <= 0 {
		return 0
	}
	return no
}

func (p *Poller) loadCursor() {
	if no := readLastNo(p.store); no > 0 {
		p.lastNo = no
		p.initialized = true
	}
}

func (p *Poller) saveCursor(no int64) {
	if p.store == nil || no <= 0 {
		return
	}
	if err := p.store.SetSystemConfig(systemConfigLastNo, strconv.FormatInt(no, 10)); err != nil {
		logger.Warnf("📰 EquationNews failed to persist cursor (%d): %v", no, err)
	}
}

func (p *Poller) run(ctx context.Context) {
	for {
		p.mu.Lock()
		enabled := p.enabled
		signalActive := hasSignalConsumers()
		p.running = enabled
		interval := p.pollInterval
		reloadCh := p.reloadCh
		p.mu.Unlock()

		if !enabled && !signalActive {
			select {
			case <-ctx.Done():
				logger.Info("⏹ EquationNews Telegram relay stopped")
				return
			case <-reloadCh:
				continue
			}
		}

		backoff := p.pollOnce(ctx)
		wait := interval
		if backoff > wait {
			wait = backoff
		}
		timer := time.NewTimer(wait)
		select {
		case <-ctx.Done():
			timer.Stop()
			p.mu.Lock()
			p.running = false
			p.mu.Unlock()
			logger.Info("⏹ EquationNews Telegram relay stopped")
			return
		case <-reloadCh:
			timer.Stop()
		case <-timer.C:
		}
	}
}

func (p *Poller) endpointURL() string {
	q := url.Values{}
	// When trading signal consumers are active, fetch all channels so signal
	// channels (oi, major, pricechange, tfmoves) are captured alongside Telegram.
	if hasSignalConsumers() || p.channelSet != nil && p.singleChan == "" {
		q.Set("limit", strconv.Itoa(multiChannelLimit))
	} else if p.singleChan != "" {
		q.Set("channel", p.singleChan)
		q.Set("limit", strconv.Itoa(defaultFetchLimit))
	} else {
		q.Set("limit", strconv.Itoa(defaultFetchLimit))
	}
	return p.baseURL + "/news?" + q.Encode()
}

// pollOnce performs one ETag-aware poll and pushes newly seen matching items.
// Returns an optional override delay when upstream asks us to back off.
func (p *Poller) pollOnce(ctx context.Context) time.Duration {
	p.mu.Lock()
	endpoint := p.endpointURL()
	etag := p.etag
	p.lastPollAt = time.Now()
	p.mu.Unlock()

	req, err := http.NewRequestWithContext(ctx, http.MethodGet, endpoint, nil)
	if err != nil {
		p.setLastError(err.Error())
		logger.Warnf("📰 EquationNews request build failed: %v", err)
		return 0
	}
	req.Header.Set("Accept", "application/json")
	if etag != "" {
		req.Header.Set("If-None-Match", etag)
	}

	resp, err := p.httpClient.Do(req)
	if err != nil {
		if ctx.Err() == nil {
			p.setLastError(err.Error())
			logger.Warnf("📰 EquationNews fetch failed: %v", err)
		}
		return 0
	}
	defer resp.Body.Close()

	if resp.StatusCode == http.StatusNotModified {
		p.setLastError("")
		return 0
	}
	if resp.StatusCode == http.StatusTooManyRequests || resp.StatusCode == http.StatusServiceUnavailable {
		delay := parseRetryAfter(resp.Header.Get("Retry-After"))
		p.setLastError(fmt.Sprintf("HTTP %d (backing off %s)", resp.StatusCode, delay))
		logger.Warnf("📰 EquationNews rate-limited/unavailable (%d), backing off %s", resp.StatusCode, delay)
		return delay
	}
	if resp.StatusCode != http.StatusOK {
		p.setLastError(fmt.Sprintf("HTTP %d", resp.StatusCode))
		logger.Warnf("📰 EquationNews unexpected status %d", resp.StatusCode)
		return 0
	}

	body, err := io.ReadAll(io.LimitReader(resp.Body, maxBodyBytes+1))
	if err != nil {
		p.setLastError(err.Error())
		logger.Warnf("📰 EquationNews read body failed: %v", err)
		return 0
	}
	if len(body) > maxBodyBytes {
		p.setLastError("response too large")
		logger.Warnf("📰 EquationNews response exceeded %d bytes", maxBodyBytes)
		return 0
	}

	var parsed newsResponse
	if err := json.Unmarshal(body, &parsed); err != nil {
		p.setLastError(err.Error())
		logger.Warnf("📰 EquationNews JSON decode failed: %v", err)
		return 0
	}

	p.mu.Lock()
	if newETag := strings.TrimSpace(resp.Header.Get("ETag")); newETag != "" {
		p.etag = newETag
	}
	p.lastError = ""
	p.mu.Unlock()

	p.processItems(parsed.Items)
	return 0
}

func (p *Poller) setLastError(msg string) {
	p.mu.Lock()
	p.lastError = msg
	p.mu.Unlock()
}

func (p *Poller) processItems(items []NewsItem) {
	if len(items) == 0 {
		return
	}
	defaultSignalFeed.Ingest(items)

	p.mu.Lock()
	enabled := p.enabled
	lastNo := p.lastNo
	initialized := p.initialized
	includeAI := p.includeAI

	if !enabled {
		p.mu.Unlock()
		return
	}

	var maxNo int64
	matched := make([]NewsItem, 0, len(items))
	for _, it := range items {
		if it.No > maxNo {
			maxNo = it.No
		}
		if p.matchesChannel(it.Channels) {
			matched = append(matched, it)
		}
	}
	if maxNo <= lastNo {
		p.mu.Unlock()
		return
	}

	// Sort oldest -> newest so Telegram receives stories in chronological order.
	sort.Slice(matched, func(i, j int) bool { return matched[i].No < matched[j].No })

	var toSend []NewsItem
	if !initialized {
		p.initialized = true
		if len(matched) > 0 {
			// On first-ever seed, send only the latest matching story as live verification.
			toSend = matched[len(matched)-1:]
		}
	} else {
		for _, it := range matched {
			if it.No > lastNo {
				toSend = append(toSend, it)
			}
		}
		if len(toSend) > maxCatchupPerPoll {
			toSend = toSend[len(toSend)-maxCatchupPerPoll:]
		}
	}

	p.lastNo = maxNo
	if len(toSend) > 0 {
		p.lastPushAt = time.Now()
		p.pushedCount += int64(len(toSend))
	}
	deliver := p.deliver
	p.mu.Unlock()

	for _, it := range toSend {
		title, msg := formatTelegramNews(it, includeAI)
		deliver(title, msg)
	}
	if len(toSend) > 0 {
		logger.Infof("📰 EquationNews pushed %d item(s) to Telegram (latest no=%d)", len(toSend), maxNo)
	}
	p.saveCursor(maxNo)
}

func (p *Poller) matchesChannel(channels []string) bool {
	if p.channelSet == nil {
		return true
	}
	for _, ch := range channels {
		if p.channelSet[strings.ToLower(strings.TrimSpace(ch))] {
			return true
		}
	}
	return false
}

func formatTelegramNews(it NewsItem, includeAI bool) (string, string) {
	title := "方程式新闻"
	if len(it.Channels) > 0 {
		primary := strings.ToLower(strings.TrimSpace(it.Channels[0]))
		if label, ok := channelLabels[primary]; ok {
			title = "方程式新闻 · " + label
		} else if primary != "" {
			title = "方程式新闻 · " + primary
		}
	}

	headline := strings.TrimSpace(it.Zh)
	if headline == "" {
		headline = strings.TrimSpace(it.En)
	}
	if headline == "" {
		headline = "(无正文内容)"
	}
	headline = truncateRunes(headline, 1800)

	var sb strings.Builder
	sb.WriteString(notify.Escape(headline))

	var meta []string
	if src := strings.TrimSpace(it.Source); src != "" {
		meta = append(meta, "<b>来源:</b> "+notify.Escape(src))
	}
	if len(it.Coins) > 0 {
		coins := make([]string, 0, len(it.Coins))
		for _, c := range it.Coins {
			if c = strings.TrimSpace(c); c != "" {
				coins = append(coins, notify.Escape(c))
			}
		}
		if len(coins) > 0 {
			meta = append(meta, "<b>币种:</b> <code>"+strings.Join(coins, ", ")+"</code>")
		}
	}
	if ts := formatNewsTime(it.Time); ts != "" {
		meta = append(meta, ts)
	}
	if len(meta) > 0 {
		sb.WriteString("\n\n")
		sb.WriteString(strings.Join(meta, " · "))
	}

	if includeAI {
		if aiText := formatAIBlock(it.AI); aiText != "" {
			sb.WriteString("\n\n")
			sb.WriteString(aiText)
		}
	}

	var links []string
	if safeURL := sanitizeLink(it.URL); safeURL != "" {
		links = append(links, fmt.Sprintf(`<a href="%s">查看原文</a>`, html.EscapeString(safeURL)))
	}
	if safeSrc := sanitizeLink(it.SourceURL); safeSrc != "" && safeSrc != it.URL {
		links = append(links, fmt.Sprintf(`<a href="%s">原始来源</a>`, html.EscapeString(safeSrc)))
	}
	if len(links) > 0 {
		sb.WriteString("\n")
		sb.WriteString(strings.Join(links, " · "))
	}

	return title, sb.String()
}

func formatAIBlock(ai *AIContent) string {
	if ai == nil {
		return ""
	}
	var lines []string
	if ai.Summary != nil && len(ai.Summary.Points) > 0 {
		lines = append(lines, "🤖 <b>AI 摘要</b>")
		for _, pt := range ai.Summary.Points {
			txt := strings.TrimSpace(pt.Zh)
			if txt == "" {
				txt = strings.TrimSpace(pt.En)
			}
			if txt != "" {
				lines = append(lines, "• "+notify.Escape(truncateRunes(txt, 240)))
			}
		}
	}
	if ai.Overview != nil && strings.EqualFold(ai.Overview.Status, "ready") {
		body := ai.Overview.Zh
		if body == nil || len(body.Paragraphs) == 0 {
			body = ai.Overview.En
		}
		if body != nil && len(body.Paragraphs) > 0 {
			var paras []string
			for i, para := range body.Paragraphs {
				if i >= 2 {
					break
				}
				if t := strings.TrimSpace(para.Text); t != "" {
					paras = append(paras, notify.Escape(truncateRunes(t, 360)))
				}
			}
			if len(paras) > 0 {
				if len(lines) > 0 {
					lines = append(lines, "")
				}
				lines = append(lines, "🤖 <b>AI 背景简评</b>")
				lines = append(lines, paras...)
			}
		}
	}
	return strings.Join(lines, "\n")
}

func formatNewsTime(raw string) string {
	if raw == "" {
		return ""
	}
	t, err := time.Parse(time.RFC3339Nano, raw)
	if err != nil {
		t, err = time.Parse(time.RFC3339, raw)
		if err != nil {
			return ""
		}
	}
	return t.In(time.Local).Format("01-02 15:04:05")
}

func sanitizeLink(raw string) string {
	u, err := url.Parse(strings.TrimSpace(raw))
	if err != nil || u == nil {
		return ""
	}
	if !strings.EqualFold(u.Scheme, "https") && !strings.EqualFold(u.Scheme, "http") {
		return ""
	}
	if u.Host == "" {
		return ""
	}
	return u.String()
}

func truncateRunes(s string, maxRunes int) string {
	if maxRunes <= 0 {
		return ""
	}
	r := []rune(s)
	if len(r) <= maxRunes {
		return s
	}
	return string(r[:maxRunes-1]) + "…"
}

func parsePollInterval(raw string) time.Duration {
	raw = strings.TrimSpace(raw)
	if raw == "" {
		return defaultPollInterval
	}
	if d, err := time.ParseDuration(raw); err == nil && d > 0 {
		if d < minPollInterval {
			return minPollInterval
		}
		return d
	}
	if secs, err := strconv.Atoi(raw); err == nil && secs > 0 {
		d := time.Duration(secs) * time.Second
		if d < minPollInterval {
			return minPollInterval
		}
		return d
	}
	return defaultPollInterval
}

func parseRetryAfter(raw string) time.Duration {
	secs, err := strconv.Atoi(strings.TrimSpace(raw))
	if err != nil || secs <= 0 {
		return 30 * time.Second
	}
	d := time.Duration(secs) * time.Second
	if d < minPollInterval {
		return minPollInterval
	}
	if d > maxRetryBackoff {
		return maxRetryBackoff
	}
	return d
}

func isDisabled(raw string) bool {
	switch strings.ToLower(strings.TrimSpace(raw)) {
	case "false", "off", "0", "no":
		return true
	default:
		return false
	}
}
