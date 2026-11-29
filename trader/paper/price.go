package paper

import (
	"context"
	"fmt"
	"net/http"
	"strconv"
	"sync"
	"time"

	"github.com/adshao/go-binance/v2/futures"
	"golang.org/x/sync/singleflight"
	"nofx/market"
	"nofx/market/bnweight"
)

// Candle.Time is the UTC opening time of a one-minute candle.
// Open is optional (0 = unknown) and only refines stop fills across gaps.
type Candle struct {
	Time                   time.Time
	Open, High, Low, Close float64
}

// PriceSource must be safe for concurrent calls. Candles1m includes the minute
// containing since; Advance filters out future and pre-order observations.
type PriceSource interface {
	Price(symbol string) (float64, error)
	Candles1m(symbol string, since time.Time) ([]Candle, error)
}

type QuantityRule struct {
	TickSize                    string // PRICE_FILTER; used only by execution-layer entry bands
	StepSize                    string
	MinQty, MaxQty, MinNotional float64
}

// SymbolRules is injectable through Config or optionally implemented by the
// PriceSource. Tests need neither exchange credentials nor network access.
type SymbolRules interface {
	QuantityRules(symbol string) (QuantityRule, error)
}

// FundingEvent is one settled perpetual funding payment time. Rate is the
// decimal rate for the interval (positive: longs pay shorts). MarkPrice is the
// venue's mark price at settlement (0 = unknown; the simulator then falls back
// to its latest mark).
type FundingEvent struct {
	Time      time.Time
	Rate      float64
	MarkPrice float64
}

// FundingSource is optionally implemented by a PriceSource (or injected through
// Config.Funding). FundingEvents returns the settlements with Time in
// [from, to], oldest first. Without a source no funding is simulated.
type FundingSource interface {
	FundingEvents(symbol string, from, to time.Time) ([]FundingEvent, error)
}

type marketPriceSource struct {
	client *futures.Client
	nowFn  func() time.Time
}

// getFundingSettlements is a seam so tests can observe the bnweight priority.
var getFundingSettlements = market.GetFundingSettlementsPriority

// FundingEvents reads Binance's public /fapi/v1/fundingRate at Low priority
// so paper funding yields to live trading requests.
func (s *marketPriceSource) FundingEvents(symbol string, from, to time.Time) ([]FundingEvent, error) {
	rows, err := getFundingSettlements(symbol, from, to, bnweight.Low)
	if err != nil {
		return nil, err
	}
	out := make([]FundingEvent, 0, len(rows))
	for _, r := range rows {
		out = append(out, FundingEvent{Time: r.Time, Rate: r.Rate, MarkPrice: r.MarkPrice})
	}
	return out, nil
}

// getKlinesRange is a seam so tests can observe the bnweight priority used.
var getKlinesRange = market.GetKlinesRangePriority

// NewMarketPriceSource uses the same public futures ticker endpoint as
// binance.FuturesTrader.GetMarketPrice and market's paginated 1m history reader.
// Do NOT construct a Binance trader: that constructor makes authenticated calls.
func NewMarketPriceSource() PriceSource {
	c := futures.NewClient("", "")
	c.HTTPClient = &http.Client{Timeout: 15 * time.Second, Transport: bnweight.Wrap(nil, bnweight.Normal)}
	return &marketPriceSource{client: c}
}

const paperPriceCacheTTL = 5 * time.Second

type paperPriceEntry struct {
	mu        sync.Mutex
	flight    singleflight.Group
	prices    map[string]float64
	fetchedAt time.Time
}

var sharedPaperPrices = struct {
	sync.Mutex
	entries map[string]*paperPriceEntry
}{entries: make(map[string]*paperPriceEntry)}

func paperPricesFor(baseURL string) *paperPriceEntry {
	sharedPaperPrices.Lock()
	defer sharedPaperPrices.Unlock()
	e := sharedPaperPrices.entries[baseURL]
	if e == nil {
		e = &paperPriceEntry{}
		sharedPaperPrices.entries[baseURL] = e
	}
	return e
}

func (e *paperPriceEntry) get(s *marketPriceSource, symbol string) (float64, error) {
	now := s.now()
	e.mu.Lock()
	if e.prices != nil && !now.Before(e.fetchedAt) && now.Sub(e.fetchedAt) < paperPriceCacheTTL {
		p, ok := e.prices[symbol]
		e.mu.Unlock()
		if ok {
			return p, nil
		}
		return 0, fmt.Errorf("price not found: %s", symbol)
	}
	e.mu.Unlock()

	val, err, _ := e.flight.Do("all", func() (interface{}, error) {
		now := s.now()
		e.mu.Lock()
		if e.prices != nil && !now.Before(e.fetchedAt) && now.Sub(e.fetchedAt) < paperPriceCacheTTL {
			prices := e.prices
			e.mu.Unlock()
			return prices, nil
		}
		e.mu.Unlock()

		rows, err := s.client.NewListPricesService().Do(context.Background())
		if err != nil {
			return nil, err
		}
		if len(rows) == 0 {
			return map[string]float64(nil), nil
		}
		prices := make(map[string]float64, len(rows))
		for _, r := range rows {
			if r == nil || r.Symbol == "" {
				continue
			}
			if p, perr := strconv.ParseFloat(r.Price, 64); perr == nil {
				prices[r.Symbol] = p
			}
		}
		e.mu.Lock()
		e.prices = prices
		e.fetchedAt = s.now()
		e.mu.Unlock()
		return prices, nil
	})
	if err != nil {
		return 0, err
	}
	prices, _ := val.(map[string]float64)
	if len(prices) == 0 {
		// Fallback if a non-Binance endpoint requires an explicit symbol param.
		rows, err := s.client.NewListPricesService().Symbol(symbol).Do(context.Background())
		if err != nil {
			return 0, err
		}
		if len(rows) == 0 {
			return 0, fmt.Errorf("price not found: %s", symbol)
		}
		return strconv.ParseFloat(rows[0].Price, 64)
	}
	if p, ok := prices[symbol]; ok {
		return p, nil
	}
	return 0, fmt.Errorf("price not found: %s", symbol)
}

func (s *marketPriceSource) Price(symbol string) (float64, error) {
	if symbol == "" {
		return 0, fmt.Errorf("empty symbol")
	}
	return paperPricesFor(s.baseURL()).get(s, symbol)
}

func (s *marketPriceSource) Candles1m(symbol string, since time.Time) ([]Candle, error) {
	now := time.Now().UTC()
	start := since.Truncate(time.Minute)
	if !now.After(start) {
		return nil, nil
	}
	// Normal, not the Low default of history paging: every paper mutation
	// (cancel/place/TP re-arm) blocks on this fetch, and a Low request held by
	// the IP weight guard for up to a minute outlives the 15s client timeout.
	rows, err := getKlinesRange(symbol, "1m", start, now, bnweight.Normal)
	if err != nil {
		return nil, err
	}
	out := make([]Candle, 0, len(rows))
	for _, r := range rows {
		out = append(out, Candle{Time: time.UnixMilli(r.OpenTime).UTC(), Open: r.Open, High: r.High, Low: r.Low, Close: r.Close})
	}
	return out, nil
}

// QuantityRules mirrors Binance's LOT_SIZE and MIN_NOTIONAL filter lookup
// using a process-wide 24h (plus 7d stale-grace) cache shared per endpoint.
func (s *marketPriceSource) QuantityRules(symbol string) (QuantityRule, error) {
	if symbol == "" {
		return QuantityRule{}, fmt.Errorf("empty futures symbol")
	}
	e := paperRulesFor(s.baseURL())
	if err := e.refresh(s, false); err != nil {
		return QuantityRule{}, err
	}
	e.mu.Lock()
	r, ok := e.rules[symbol]
	e.mu.Unlock()
	if ok {
		return r, nil
	}
	if err := e.refresh(s, true); err != nil {
		return QuantityRule{}, err
	}
	e.mu.Lock()
	r, ok = e.rules[symbol]
	e.mu.Unlock()
	if ok {
		return r, nil
	}
	return QuantityRule{}, fmt.Errorf("%s trading rules not found", symbol)
}

func (s *marketPriceSource) OrderBook(symbol string, depth int) ([][]float64, [][]float64, error) {
	// Binance permits only these REST depth limits.
	limit := 5
	for _, n := range []int{5, 10, 20, 50, 100, 500, 1000} {
		limit = n
		if n >= depth {
			break
		}
	}
	book, err := s.client.NewDepthService().Symbol(symbol).Limit(limit).Do(context.Background())
	if err != nil {
		return nil, nil, err
	}
	bids, asks := make([][]float64, 0, len(book.Bids)), make([][]float64, 0, len(book.Asks))
	for _, r := range book.Bids {
		price, quantity, e := r.Parse()
		if e != nil {
			return nil, nil, e
		}
		bids = append(bids, []float64{price, quantity})
	}
	for _, r := range book.Asks {
		price, quantity, e := r.Parse()
		if e != nil {
			return nil, nil, e
		}
		asks = append(asks, []float64{price, quantity})
	}
	return bids, asks, nil
}
