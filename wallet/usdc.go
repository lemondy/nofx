// Package wallet provides shared wallet utilities (USDC balance queries, etc.)
package wallet

import (
	"bytes"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"math/big"
	"net/http"
	"nofx/logger"
	"nofx/security"
	"strings"
	"time"
)

const (
	BaseRPCURL       = "https://mainnet.base.org"
	USDCContractBase = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
	USDCDecimals     = 6
)

var (
	baseRPCURL    = BaseRPCURL
	rpcHTTPClient = &http.Client{Timeout: 10 * time.Second}
)

func normalizeEVMAddress(address string) (string, error) {
	addrNoPre := strings.TrimPrefix(strings.ToLower(strings.TrimSpace(address)), "0x")
	if len(addrNoPre) != 40 {
		return "", fmt.Errorf("invalid EVM address length: %d", len(addrNoPre))
	}
	if _, err := hex.DecodeString(addrNoPre); err != nil {
		return "", fmt.Errorf("invalid EVM address hex: %w", err)
	}
	return addrNoPre, nil
}

// QueryUSDCBalance queries USDC balance on Base chain and returns as float64
func QueryUSDCBalance(address string) (float64, error) {
	balanceStr, err := queryUSDCBalanceStr(address)
	if err != nil {
		return 0, err
	}
	var balance float64
	_, err = fmt.Sscanf(balanceStr, "%f", &balance)
	if err != nil {
		return 0, fmt.Errorf("failed to parse balance: %w", err)
	}
	return balance, nil
}

// QueryUSDCBalanceStr queries USDC balance on Base chain and returns as formatted string
func QueryUSDCBalanceStr(address string) string {
	balanceStr, err := queryUSDCBalanceStr(address)
	if err != nil {
		logger.Warnf("wallet: USDC balance query failed for %s: %v", address, err)
		return "0.00"
	}
	return balanceStr
}

func queryUSDCBalanceStr(address string) (string, error) {
	addrNoPre, err := normalizeEVMAddress(address)
	if err != nil {
		return "", err
	}

	// Build balanceOf(address) call data
	// Function selector: 0x70a08231
	data := "0x70a08231" + fmt.Sprintf("%064s", addrNoPre)

	payload := map[string]interface{}{
		"jsonrpc": "2.0",
		"method":  "eth_call",
		"params": []interface{}{
			map[string]string{
				"to":   USDCContractBase,
				"data": data,
			},
			"latest",
		},
		"id": 1,
	}

	body, err := json.Marshal(payload)
	if err != nil {
		return "", fmt.Errorf("marshal RPC payload: %w", err)
	}

	resp, err := rpcHTTPClient.Post(baseRPCURL, "application/json", bytes.NewReader(body))
	if err != nil {
		return "", fmt.Errorf("RPC request failed: %w", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		return "", fmt.Errorf("RPC HTTP status %d", resp.StatusCode)
	}

	respBody, err := security.ReadResponseBody(resp.Body)
	if err != nil {
		return "", fmt.Errorf("read RPC response: %w", err)
	}

	var rpcResp struct {
		Result string `json:"result"`
		Error  *struct {
			Code    int    `json:"code"`
			Message string `json:"message"`
		} `json:"error"`
	}
	if err := json.Unmarshal(respBody, &rpcResp); err != nil {
		return "", fmt.Errorf("decode RPC response: %w", err)
	}
	if rpcResp.Error != nil {
		return "", fmt.Errorf("RPC error %d: %s", rpcResp.Error.Code, rpcResp.Error.Message)
	}

	// Parse hex result
	hexStr := strings.TrimPrefix(strings.TrimSpace(rpcResp.Result), "0x")
	if hexStr == "" || hexStr == "0" {
		return "0.00", nil
	}

	balance, ok := new(big.Int).SetString(hexStr, 16)
	if !ok {
		return "", fmt.Errorf("invalid hex balance result: %q", rpcResp.Result)
	}

	// Convert to decimal with 6 decimals
	divisor := new(big.Int).Exp(big.NewInt(10), big.NewInt(USDCDecimals), nil)
	whole := new(big.Int).Div(balance, divisor)
	remainder := new(big.Int).Mod(balance, divisor)

	return fmt.Sprintf("%d.%06d", whole, remainder), nil
}
