package binance_stocks

import (
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

// The adapter has no account-wide position endpoint: GetPositions must fail
// instead of reporting a successful empty (flat) account.
func TestGetPositionsFailsInsteadOfReportingFlatAccount(t *testing.T) {
	tr := &StocksTrader{}
	pos, err := tr.GetPositions()
	if err == nil {
		t.Fatalf("GetPositions returned success with %v; want an error", pos)
	}
}

// stocksServer fakes the three endpoints GetBalance touches. quotes maps a
// ticker to its price string; a missing ticker answers 404.
func stocksServer(t *testing.T, balances string, quotes map[string]string) *StocksTrader {
	t.Helper()
	mux := http.NewServeMux()
	mux.HandleFunc("/sapi/v3/account", func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte(`{"balances":` + balances + `}`))
	})
	mux.HandleFunc("/sapi/v1/equity/market/exchangeInfo", func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte(`{"symbols":[{"symbol":"AAPL"},{"symbol":"NVDA"}]}`))
	})
	mux.HandleFunc("/sapi/v1/equity/market/quote", func(w http.ResponseWriter, r *http.Request) {
		px, ok := quotes[r.URL.Query().Get("symbol")]
		if !ok {
			http.Error(w, `{"code":-1121,"msg":"no quote"}`, http.StatusNotFound)
			return
		}
		_, _ = w.Write([]byte(`{"symbol":"x","price":"` + px + `"}`))
	})
	srv := httptest.NewServer(mux)
	t.Cleanup(srv.Close)
	t.Setenv("BINANCE_STOCKS_BASE", srv.URL)
	return NewStocksTrader("k", "s")
}

// Stock holdings must count at market value, otherwise buying shares looks
// like a drawdown (cash drops, equity does not come back).
func TestGetBalanceIncludesStockHoldingsAtMarketValue(t *testing.T) {
	tr := stocksServer(t,
		`[{"asset":"USDT","free":"100","locked":"20"},{"asset":"AAPL","free":"2","locked":"1"},{"asset":"BTC","free":"5","locked":"0"}]`,
		map[string]string{"AAPL": "150"})
	bal, err := tr.GetBalance()
	if err != nil {
		t.Fatal(err)
	}
	// 120 cash + 3*150 holdings; BTC is not an equity and is ignored.
	if got := bal["totalEquity"].(float64); got != 570 {
		t.Fatalf("totalEquity %v, want 570", got)
	}
	if got := bal["availableBalance"].(float64); got != 100 {
		t.Fatalf("availableBalance %v, want 100", got)
	}
}

// A missing quote must be an error, not an understated equity.
func TestGetBalanceErrorsWhenAHoldingCannotBeValued(t *testing.T) {
	tr := stocksServer(t,
		`[{"asset":"USDT","free":"100","locked":"0"},{"asset":"NVDA","free":"4","locked":"0"}]`,
		map[string]string{})
	bal, err := tr.GetBalance()
	if err == nil {
		t.Fatalf("GetBalance succeeded with %v; want an error when the quote is unavailable", bal)
	}
	if !strings.Contains(err.Error(), "NVDA") {
		t.Fatalf("error should name the holding: %v", err)
	}
}

// Cash-only accounts need no equity lookups.
func TestGetBalanceCashOnly(t *testing.T) {
	tr := stocksServer(t, `[{"asset":"USDC","free":"50","locked":"5"}]`, nil)
	bal, err := tr.GetBalance()
	if err != nil || bal["totalEquity"].(float64) != 55 {
		t.Fatalf("cash-only: %v %v", bal, err)
	}
}

func TestTradingSessionAt5x23(t *testing.T) {
	loc, _ := time.LoadLocation("America/New_York")
	cases := []struct {
		name string
		at   time.Time
		want string
	}{
		{"overnight sun 21:00 ET", time.Date(2026, 10, 11, 21, 0, 0, 0, loc), "24H"},
		{"overnight mon 02:00 ET", time.Date(2026, 10, 12, 2, 0, 0, 0, loc), "24H"},
		{"pre-market mon 08:00 ET", time.Date(2026, 10, 12, 8, 0, 0, 0, loc), "EXTENDED"},
		{"regular mon 10:00 ET", time.Date(2026, 10, 12, 10, 0, 0, 0, loc), "RTH"},
		{"after-hours mon 17:00 ET", time.Date(2026, 10, 12, 17, 0, 0, 0, loc), "EXTENDED"},
		{"closed daily break 20:30 ET", time.Date(2026, 10, 12, 20, 30, 0, 0, loc), "RTH"},
	}
	for _, tc := range cases {
		if got := TradingSessionAt(tc.at); got != tc.want {
			t.Errorf("%s: TradingSessionAt=%q, want %q", tc.name, got, tc.want)
		}
	}
}

type stocksRT func(*http.Request) (*http.Response, error)

func (f stocksRT) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

func TestStepSizeForCacheMissNoPanic(t *testing.T) {
	tr := NewStocksTrader("k", "s")
	tr.rules = map[string]EquitySymbol{"AAPL": {Symbol: "AAPL", StepSize: "0.01"}}
	tr.rulesTime = time.Now()
	tr.client.http = &http.Client{Transport: stocksRT(func(r *http.Request) (*http.Response, error) {
		return &http.Response{
			StatusCode: http.StatusOK,
			Header:     make(http.Header),
			Body:       io.NopCloser(strings.NewReader(`{"symbols":[{"symbol":"NVDA","stepSize":"0.001"}]}`)),
		}, nil
	})}
	step, err := tr.stepSizeFor("NVDA")
	if err != nil || step != "0.001" {
		t.Fatalf("stepSizeFor(NVDA) = %q, %v; want 0.001, nil", step, err)
	}
}

func TestPlaceLimitRejectsClosedAndMapsTradingSession(t *testing.T) {
	loc, _ := time.LoadLocation("America/New_York")
	var gotSession string
	tr := NewStocksTrader("k", "s")
	tr.client.http = &http.Client{Transport: stocksRT(func(r *http.Request) (*http.Response, error) {
		_ = r.ParseForm()
		gotSession = r.FormValue("tradingSession")
		return &http.Response{
			StatusCode: http.StatusOK,
			Header:     make(http.Header),
			Body:       io.NopCloser(strings.NewReader(`{"orderId":1,"symbol":"AAPL","status":"NEW","tradingSession":"` + gotSession + `"}`)),
		}, nil
	})}

	// Closed session (daily break 20:30 ET) must be rejected before HTTP call.
	if _, err := tr.placeLimitAt("AAPLBUSDT", "BUY", 1, 100, time.Date(2026, 10, 12, 20, 30, 0, 0, loc)); err == nil {
		t.Fatal("expected PlaceLimit during closed session to return error")
	}

	// Overnight Sunday 21:30 ET maps to 24H.
	res, err := tr.placeLimitAt("AAPLUSDT", "BUY", 1, 100, time.Date(2026, 10, 11, 21, 30, 0, 0, loc))
	if err != nil || gotSession != "24H" || res["tradingSession"] != "24H" {
		t.Fatalf("overnight PlaceLimit: res=%v gotSession=%q err=%v", res, gotSession, err)
	}
}
