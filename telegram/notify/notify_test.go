package notify

import (
	"strings"
	"testing"

	"nofx/store"
)

// formatMessage must produce the HTML envelope (bold badge+trader, dim stamp)
// and callers' dynamic values must survive Telegram's HTML parser.
func TestFormatMessageHTMLEnvelope(t *testing.T) {
	out := formatMessage("ORDER", "mac-nofx", "<b>🔻 开空 BRUSDT</b>\n数量 <code>164</code>")
	if !strings.HasPrefix(out, "<b>📊 mac-nofx</b> · <i>") {
		t.Fatalf("missing badge/title/stamp envelope: %q", out)
	}
	if !strings.Contains(out, "<b>🔻 开空 BRUSDT</b>") {
		t.Fatalf("body must be passed through as HTML: %q", out)
	}
}

func TestEscape(t *testing.T) {
	got := Escape(`<err>&"x"`)
	want := "&lt;err&gt;&amp;\"x\""
	if got != want {
		t.Fatalf("Escape = %q, want %q", got, want)
	}
	// Plain symbols pass through untouched.
	if s := Escape("xyz:HOOD"); s != "xyz:HOOD" {
		t.Fatalf("plain symbol changed: %q", s)
	}
}

func TestKindBadge(t *testing.T) {
	cases := map[string]string{"ORDER": "📊", "RISK": "🛡️", "ALERT": "🚨", "COT": "💭", "NEWS": "📰", "WHATEVER": "📣"}
	for kind, want := range cases {
		if got := kindBadge(kind); got != want {
			t.Fatalf("kindBadge(%q) = %q, want %q", kind, got, want)
		}
	}
}

func TestNotifyNewsUsesIsolatedQueueWithPreviewDisabled(t *testing.T) {
	mu.Lock()
	oldSt := st
	oldQueue := queue
	oldNewsQueue := newsQueue
	st = &store.Store{}
	queue = make(chan outgoingMsg, 2)
	newsQueue = make(chan outgoingMsg, 2)
	mu.Unlock()
	t.Cleanup(func() {
		mu.Lock()
		st = oldSt
		queue = oldQueue
		newsQueue = oldNewsQueue
		mu.Unlock()
	})

	NotifyNews("方程式新闻", "测试正文")
	select {
	case <-queue:
		t.Fatal("news must not use trading alert queue")
	default:
	}
	select {
	case got := <-newsQueue:
		if !got.disablePreview || !strings.Contains(got.text, "📰 方程式新闻") || !strings.Contains(got.text, "测试正文") {
			t.Fatalf("unexpected news item: %+v", got)
		}
	default:
		t.Fatal("expected item in newsQueue")
	}
}

func TestFormatHistoryBody(t *testing.T) {
	raw := "<b>来源:</b> CoinDesk\n<a href=\"https://eqn.news/s/1?a=1&amp;b=2\">查看原文</a> · <code>BTC &lt; 100k</code>"
	got := formatHistoryBody(raw)
	want := "来源: CoinDesk\n查看原文 (https://eqn.news/s/1?a=1&b=2) · BTC < 100k"
	if got != want {
		t.Fatalf("formatHistoryBody = %q, want %q", got, want)
	}
}
