package wallet

import (
	"io"
	"net/http"
	"strings"
	"testing"
)

type roundTripFunc func(*http.Request) (*http.Response, error)

func (f roundTripFunc) RoundTrip(r *http.Request) (*http.Response, error) {
	return f(r)
}

func mockRPCClient(status int, body string) *http.Client {
	return &http.Client{
		Transport: roundTripFunc(func(r *http.Request) (*http.Response, error) {
			return &http.Response{
				StatusCode: status,
				Header:     http.Header{"Content-Type": []string{"application/json"}},
				Body:       io.NopCloser(strings.NewReader(body)),
				Request:    r,
			}, nil
		}),
	}
}

func TestQueryUSDCBalanceValidationAndParsing(t *testing.T) {
	origURL := baseRPCURL
	origClient := rpcHTTPClient
	t.Cleanup(func() {
		baseRPCURL = origURL
		rpcHTTPClient = origClient
	})
	baseRPCURL = "https://rpc.test"

	addr := "0x1111111111111111111111111111111111111111"

	t.Run("invalid addresses rejected before HTTP", func(t *testing.T) {
		rpcHTTPClient = &http.Client{
			Transport: roundTripFunc(func(r *http.Request) (*http.Response, error) {
				t.Fatalf("HTTP request should not be sent for invalid address")
				return nil, nil
			}),
		}
		for _, bad := range []string{"", "0x123", "not-hex-" + strings.Repeat("z", 32), "0x" + strings.Repeat("a", 41)} {
			if _, err := QueryUSDCBalance(bad); err == nil {
				t.Errorf("expected error for invalid address %q", bad)
			}
		}
	})

	t.Run("valid balance parsed with 6 decimals", func(t *testing.T) {
		// 1_234_567 -> 1.234567 USDC
		rpcHTTPClient = mockRPCClient(http.StatusOK, `{"jsonrpc":"2.0","id":1,"result":"0x12d687"}`)

		gotStr := QueryUSDCBalanceStr(addr)
		if gotStr != "1.234567" {
			t.Fatalf("got %q, want %q", gotStr, "1.234567")
		}
		got, err := QueryUSDCBalance(addr)
		if err != nil {
			t.Fatalf("unexpected error: %v", err)
		}
		if got != 1.234567 {
			t.Fatalf("got %f, want 1.234567", got)
		}
	})

	t.Run("zero balance", func(t *testing.T) {
		rpcHTTPClient = mockRPCClient(http.StatusOK, `{"jsonrpc":"2.0","id":1,"result":"0x0"}`)

		if got := QueryUSDCBalanceStr(addr); got != "0.00" {
			t.Fatalf("got %q, want %q", got, "0.00")
		}
	})

	t.Run("invalid hex result returns error", func(t *testing.T) {
		rpcHTTPClient = mockRPCClient(http.StatusOK, `{"jsonrpc":"2.0","id":1,"result":"0xZZZZ"}`)

		if _, err := QueryUSDCBalance(addr); err == nil {
			t.Fatal("expected error for invalid hex balance")
		}
		if got := QueryUSDCBalanceStr(addr); got != "0.00" {
			t.Fatalf("QueryUSDCBalanceStr fallback = %q, want 0.00", got)
		}
	})

	t.Run("RPC error and HTTP status error propagated", func(t *testing.T) {
		rpcHTTPClient = mockRPCClient(http.StatusOK, `{"jsonrpc":"2.0","id":1,"error":{"code":-32000,"message":"boom"}}`)
		if _, err := QueryUSDCBalance(addr); err == nil || !strings.Contains(err.Error(), "boom") {
			t.Fatalf("expected RPC error containing boom, got %v", err)
		}

		rpcHTTPClient = mockRPCClient(http.StatusBadGateway, `bad gateway`)
		if _, err := QueryUSDCBalance(addr); err == nil || !strings.Contains(err.Error(), "502") {
			t.Fatalf("expected HTTP 502 error, got %v", err)
		}
	})
}
