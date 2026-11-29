// Package notify pushes trading events (order fills, risk alerts) to the
// Telegram chat bound in Settings → Telegram. It is intentionally separate
// from the interactive telegram bot package so traders can use it without
// importing the API layer.
//
// Usage: call Init once with the store at startup, then Notify from anywhere.
// Sending is asynchronous with a bounded queue and a simple per-minute rate
// limit so a burst of failures can never block or flood the trading loop.
package notify

import (
	"fmt"
	"html"
	"regexp"
	"strings"
	"sync"
	"time"

	"nofx/logger"
	"nofx/store"

	tgbotapi "github.com/go-telegram-bot-api/telegram-bot-api/v5"
)

var (
	mu          sync.RWMutex
	st          *store.Store
	bot         *tgbotapi.BotAPI
	chatID      int64
	botToken    string
	lastRefresh time.Time

	queue       chan outgoingMsg
	newsQueue   chan outgoingMsg
	once        sync.Once
	dropped     int
	newsDropped int
	droppedMu   sync.Mutex
)

type outgoingMsg struct {
	kind           string
	title          string
	body           string
	text           string
	disablePreview bool
}

const (
	queueSize       = 32
	newsQueueSize   = 64
	maxMsgsPerMin   = 20
	maxNewsPerMin   = 12
	refreshInterval = time.Minute
)

// Init wires the store used to resolve the bot token and bound chat.
// Safe to call multiple times; later calls replace the store.
func Init(s *store.Store) {
	mu.Lock()
	st = s
	mu.Unlock()
	once.Do(func() {
		queue = make(chan outgoingMsg, queueSize)
		newsQueue = make(chan outgoingMsg, newsQueueSize)
		go senderLoop()
	})
}

// Notify enqueues a trading event for Telegram delivery (non-blocking).
// kind is a short tag like "ORDER" or "ALERT" rendered as the message badge.
// title is the trader name; message is the body. The body may contain HTML
// tags (<b>, <i>, <code>) for rich rendering — escape dynamic values with
// Escape so stray <>& never break Telegram's HTML parsing.
func Notify(kind, title, message string) {
	enqueue(queue, kind, title, message, false, false)
}

// NotifyNews enqueues a market/news update on a dedicated lower-priority queue
// with web-page link previews disabled so news bursts never starve trading alerts.
func NotifyNews(title, message string) {
	enqueue(newsQueue, "NEWS", title, message, true, true)
}

func enqueue(ch chan outgoingMsg, kind, title, message string, disablePreview, isNews bool) {
	mu.RLock()
	configured := st != nil && ch != nil
	mu.RUnlock()
	if !configured {
		return
	}

	item := outgoingMsg{
		kind:           kind,
		title:          title,
		body:           formatHistoryBody(message),
		text:           formatMessage(kind, title, message),
		disablePreview: disablePreview,
	}

	select {
	case ch <- item:
	default:
		droppedMu.Lock()
		if isNews {
			newsDropped++
		} else {
			dropped++
		}
		droppedMu.Unlock()
	}
}

// Escape escapes the HTML-special characters (& < >) so dynamic values
// (symbols, error strings, reasoning text) can be embedded in rich bodies.
func Escape(s string) string {
	r := strings.NewReplacer(
		"&", "&amp;",
		"<", "&lt;",
		">", "&gt;",
	)
	return r.Replace(s)
}

// kindBadge maps a notify kind to its headline emoji.
func kindBadge(kind string) string {
	switch kind {
	case "ORDER":
		return "📊"
	case "RISK":
		return "🛡️"
	case "ALERT":
		return "🚨"
	case "COT":
		return "💭"
	case "NEWS":
		return "📰"
	default:
		return "📣"
	}
}

// formatMessage renders the final HTML text: bold badge+trader headline with a
// dim timestamp, then the body (already HTML from the caller).
func formatMessage(kind, title, message string) string {
	var sb strings.Builder
	sb.WriteString(fmt.Sprintf("<b>%s %s</b> · <i>%s</i>\n",
		kindBadge(kind), Escape(title), time.Now().Format("01-02 15:04:05")))
	sb.WriteString(message)
	return sb.String()
}

// sendMessage delivers one message with HTML rendering, falling back to plain
// text when Telegram rejects the markup (a stray < or & in a legacy body must
// never cost us the alert itself).
func sendMessage(item outgoingMsg) (bool, string) {
	msg := tgbotapi.NewMessage(chatID, item.text)
	msg.ParseMode = "HTML"
	msg.DisableWebPagePreview = item.disablePreview
	if _, err := bot.Send(msg); err != nil {
		logger.Warnf("Telegram notify HTML send failed (%v), retrying as plain text", err)
		plain := tgbotapi.NewMessage(chatID, item.text)
		plain.ParseMode = ""
		plain.DisableWebPagePreview = item.disablePreview
		if _, err := bot.Send(plain); err != nil {
			logger.Warnf("Telegram notify failed: %v", err)
			return false, err.Error()
		}
	}
	return true, ""
}

// senderLoop is the single delivery goroutine.
func senderLoop() {
	ticker := time.NewTicker(refreshInterval)
	defer ticker.Stop()

	var sent timestamps
	var newsSent timestamps
	deliver := func(item outgoingMsg, isNews bool) {
		if !ensureClient() {
			return
		}
		trimOld(&sent)
		trimOld(&newsSent)
		if len(sent) >= maxMsgsPerMin || (isNews && len(newsSent) >= maxNewsPerMin) {
			droppedMu.Lock()
			if isNews {
				newsDropped++
			} else {
				dropped++
			}
			droppedMu.Unlock()
			return
		}
		ok, errMsg := sendMessage(item)
		status := "sent"
		if !ok {
			status = "failed"
		}
		mu.RLock()
		s := st
		mu.RUnlock()
		if s != nil {
			if recErr := s.TelegramConfig().RecordPush(item.kind, item.title, item.body, status, errMsg); recErr != nil {
				logger.Warnf("Telegram push history record failed: %v", recErr)
			}
		}
		if ok {
			now := time.Now()
			sent = append(sent, now)
			if isNews {
				newsSent = append(newsSent, now)
			}
		}
	}

	for {
		// Prioritize trading alerts whenever both queues have pending items.
		select {
		case item := <-queue:
			deliver(item, false)
			continue
		default:
		}
		select {
		case item := <-queue:
			deliver(item, false)
		case item := <-newsQueue:
			deliver(item, true)
		case <-ticker.C:
			// Re-resolve token/chat so settings changes take effect.
			mu.Lock()
			lastRefresh = time.Time{}
			mu.Unlock()
			ensureClient()
			droppedMu.Lock()
			if dropped > 0 {
				logger.Warnf("Telegram notify: %d messages dropped (queue full or rate limit)", dropped)
				dropped = 0
			}
			if newsDropped > 0 {
				logger.Infof("Telegram news notify: %d news messages dropped (queue full or rate limit)", newsDropped)
				newsDropped = 0
			}
			droppedMu.Unlock()
		}
	}
}

// ensureClient lazily creates/refreshes the bot client from the DB config.
func ensureClient() bool {
	mu.RLock()
	s := st
	refreshed := lastRefresh
	mu.RUnlock()

	if s == nil {
		return false
	}
	mu.RLock()
	ready := bot != nil && botToken != "" && chatID != 0
	mu.RUnlock()
	if ready && time.Since(refreshed) < refreshInterval {
		return true
	}

	cfg, err := s.TelegramConfig().Get()
	if err != nil || cfg.BotToken == "" {
		return false
	}
	chatIDFromDB, err := s.TelegramConfig().GetBoundChatID()
	if err != nil || chatIDFromDB == 0 {
		return false
	}

	mu.Lock()
	defer mu.Unlock()
	if bot == nil || cfg.BotToken != botToken {
		newBot, err := tgbotapi.NewBotAPI(cfg.BotToken)
		if err != nil {
			logger.Warnf("Telegram notify: bot init failed: %v", err)
			return false
		}
		bot = newBot
		botToken = cfg.BotToken
	}
	chatID = chatIDFromDB
	lastRefresh = time.Now()
	return true
}

// timestamps is a tiny sliding window for rate limiting.
type timestamps []time.Time

func trimOld(ts *timestamps) {
	cutoff := time.Now().Add(-time.Minute)
	keep := (*ts)[:0]
	for _, t := range *ts {
		if t.After(cutoff) {
			keep = append(keep, t)
		}
	}
	*ts = keep
}

var (
	anchorTagRe = regexp.MustCompile(`(?is)<a\s+href="([^"]+)"[^>]*>(.*?)</a>`)
	htmlTagRe   = regexp.MustCompile(`(?is)</?(?:b|strong|i|em|u|s|code|pre|a)(?:\s+[^>]*)?>`)
)

// formatHistoryBody converts Telegram HTML markup into readable plain text for safe UI display.
func formatHistoryBody(raw string) string {
	s := anchorTagRe.ReplaceAllStringFunc(raw, func(match string) string {
		sub := anchorTagRe.FindStringSubmatch(match)
		if len(sub) != 3 {
			return match
		}
		label := strings.TrimSpace(htmlTagRe.ReplaceAllString(sub[2], ""))
		href := strings.TrimSpace(html.UnescapeString(sub[1]))
		if label == "" {
			return href
		}
		if href == "" {
			return label
		}
		return fmt.Sprintf("%s (%s)", label, href)
	})
	s = htmlTagRe.ReplaceAllString(s, "")
	return strings.TrimSpace(html.UnescapeString(s))
}
