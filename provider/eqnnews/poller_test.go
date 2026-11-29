package eqnnews

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"strings"
	"testing"
	"time"
)

type rtFunc func(*http.Request) (*http.Response, error)

func (f rtFunc) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

type memCursorStore struct {
	data map[string]string
}

func (m *memCursorStore) GetSystemConfig(key string) (string, error) {
	return m.data[key], nil
}

func (m *memCursorStore) SetSystemConfig(key, value string) error {
	if m.data == nil {
		m.data = make(map[string]string)
	}
	m.data[key] = value
	return nil
}

func jsonResp(status int, header http.Header, v any) *http.Response {
	norm := http.Header{}
	for k, vals := range header {
		for _, val := range vals {
			norm.Add(k, val)
		}
	}
	var body string
	if v != nil {
		b, _ := json.Marshal(v)
		body = string(b)
	}
	return &http.Response{
		StatusCode: status,
		Header:     norm,
		Body:       io.NopCloser(strings.NewReader(body)),
	}
}

func TestPollerSeedETagRestartAndOrdering(t *testing.T) {
	st := &memCursorStore{}
	var delivered []struct{ title, body string }
	deliver := func(title, body string) {
		delivered = append(delivered, struct{ title, body string }{title, body})
	}

	step := 0
	client := &http.Client{Transport: rtFunc(func(r *http.Request) (*http.Response, error) {
		switch step {
		case 0:
			h := http.Header{"ETag": {`"v1"`}}
			return jsonResp(http.StatusOK, h, newsResponse{
				Items: []NewsItem{
					{No: 102, Time: "2026-11-28T13:00:00Z", Channels: []string{"main"}, Source: "EquationNews", Zh: "最新一条快讯", URL: "https://eqn.news/main/102"},
					{No: 101, Time: "2026-11-28T12:55:00Z", Channels: []string{"cz"}, Source: "CZ", Zh: "更早一条", URL: "https://eqn.news/monitor/101"},
				},
			}), nil
		case 1:
			if r.Header.Get("If-None-Match") != `"v1"` {
				t.Fatalf("missing If-None-Match: %q", r.Header.Get("If-None-Match"))
			}
			return jsonResp(http.StatusNotModified, nil, nil), nil
		default:
			h := http.Header{"ETag": {`"v2"`}}
			return jsonResp(http.StatusOK, h, newsResponse{
				Items: []NewsItem{
					{No: 104, Time: "2026-11-28T13:05:00Z", Channels: []string{"major"}, Source: "Price Monitor", Zh: "第二条新消息", Coins: []string{"BTC"}, URL: "https://eqn.news/monitor/104"},
					{No: 103, Time: "2026-11-28T13:04:00Z", Channels: []string{"binance"}, Source: "Binance EN", Zh: "第一条新消息", URL: "https://eqn.news/main/103"},
					{No: 102, Time: "2026-11-28T13:00:00Z", Channels: []string{"main"}, Source: "EquationNews", Zh: "旧消息", URL: "https://eqn.news/main/102"},
				},
			}), nil
		}
	})}

	cfg := Config{Enabled: true, Channels: "all", PollSeconds: 15, IncludeAI: true}
	p := newPoller("https://api.eqn.news/public/v1", client, st, cfg, deliver)

	// Step 0: first seed sends only newest item (102), persists 102.
	p.pollOnce(context.Background())
	if len(delivered) != 1 || !strings.Contains(delivered[0].body, "最新一条快讯") || st.data[systemConfigLastNo] != "102" {
		t.Fatalf("initial seed failed: delivered=%+v cursor=%q", delivered, st.data[systemConfigLastNo])
	}

	// Step 1: 304 Not Modified -> no new deliveries.
	step = 1
	p.pollOnce(context.Background())
	if len(delivered) != 1 {
		t.Fatalf("304 should deliver nothing, got %d", len(delivered))
	}

	// Step 2: simulate restart with persisted cursor 102 -> delivers 103 then 104 in order.
	p2 := newPoller("https://api.eqn.news/public/v1", client, st, cfg, deliver)
	step = 2
	p2.pollOnce(context.Background())
	if len(delivered) != 3 {
		t.Fatalf("expected 3 total delivered after restart poll, got %d", len(delivered))
	}
	if !strings.Contains(delivered[1].body, "第一条新消息") || !strings.Contains(delivered[2].body, "第二条新消息") {
		t.Fatalf("expected chronological order 103 then 104, got %+v", delivered[1:])
	}
	if st.data[systemConfigLastNo] != "104" {
		t.Fatalf("cursor=%q want 104", st.data[systemConfigLastNo])
	}
}

func TestChannelFilteringBackoffAndLiveApply(t *testing.T) {
	st := &memCursorStore{data: map[string]string{systemConfigLastNo: "100"}}
	var urls []string
	var delivered []string
	client := &http.Client{Transport: rtFunc(func(r *http.Request) (*http.Response, error) {
		urls = append(urls, r.URL.String())
		if len(urls) == 1 {
			return jsonResp(http.StatusOK, nil, newsResponse{
				Items: []NewsItem{
					{No: 102, Channels: []string{"cz"}, Zh: "推特闲聊"},
					{No: 101, Channels: []string{"tradfi"}, Zh: "美股宏观要闻", URL: "https://eqn.news/tradfi/101"},
				},
			}), nil
		}
		return jsonResp(http.StatusTooManyRequests, http.Header{"Retry-After": {"45"}}, nil), nil
	})}

	p := newPoller("https://api.eqn.news/public/v1", client, st, Config{
		Enabled: true, Channels: "main,tradfi,unknown_ignored", PollSeconds: 15, IncludeAI: true,
	}, func(title, body string) {
		delivered = append(delivered, title+":"+body)
	})
	p.pollOnce(context.Background())
	if len(delivered) != 1 || !strings.Contains(delivered[0], "美股宏观要闻") || strings.Contains(delivered[0], "推特闲聊") {
		t.Fatalf("channel filter mismatch: %+v", delivered)
	}
	if st.data[systemConfigLastNo] != "102" {
		t.Fatalf("cursor should still advance to maxNo=102, got %q", st.data[systemConfigLastNo])
	}

	delay := p.pollOnce(context.Background())
	if delay != 45*time.Second {
		t.Fatalf("429 Retry-After delay=%s, want 45s", delay)
	}

	p.applyConfig(Config{Enabled: true, Channels: "binance", PollSeconds: 30, IncludeAI: false})
	if !strings.Contains(p.endpointURL(), "channel=binance") || p.pollInterval != 30*time.Second || p.includeAI {
		t.Fatalf("applyConfig failed: url=%s interval=%s ai=%v", p.endpointURL(), p.pollInterval, p.includeAI)
	}
}

func TestFormatTelegramNewsWithAIAndEscaping(t *testing.T) {
	item := NewsItem{
		No:        6311,
		Time:      "2026-11-28T12:00:00.000Z",
		Channels:  []string{"binance", "main"},
		Source:    "Binance <EN>",
		Zh:        "",
		En:        "Binance Will List <XYZ> & Token",
		Coins:     []string{"XYZ", "BTC"},
		URL:       "https://eqn.news/main/6311",
		SourceURL: "https://www.binance.com/en/support?a=1&b=2",
		AI: &AIContent{
			Summary: &AISummary{
				Type:   "listing",
				Points: []BilingualText{{Zh: "11 月 28 日上线 <现货>", En: "Spot opens Nov 28"}},
			},
			Overview: &AIOverview{
				Status: "ready",
				Zh:     &OverviewBody{Paragraphs: []OverviewParagraph{{Text: "项目背景补充说明。"}}},
			},
		},
	}

	title, body := formatTelegramNews(item, true)
	if title != "方程式新闻 · 币安公告" {
		t.Fatalf("title=%q", title)
	}
	for _, want := range []string{
		"Binance Will List &lt;XYZ&gt; &amp; Token",
		"Binance &lt;EN&gt;",
		"<code>XYZ, BTC</code>",
		"🤖 <b>AI 摘要</b>",
		"• 11 月 28 日上线 &lt;现货&gt;",
		"🤖 <b>AI 背景简评</b>",
		"项目背景补充说明。",
		`<a href="https://eqn.news/main/6311">查看原文</a>`,
		`<a href="https://www.binance.com/en/support?a=1&amp;b=2">原始来源</a>`,
	} {
		if !strings.Contains(body, want) {
			t.Fatalf("body missing %q in:\n%s", want, body)
		}
	}

	_, bodyNoAI := formatTelegramNews(item, false)
	if strings.Contains(bodyNoAI, "AI 摘要") || strings.Contains(bodyNoAI, "AI 背景简评") {
		t.Fatalf("includeAI=false should omit AI section, got:\n%s", bodyNoAI)
	}
}
