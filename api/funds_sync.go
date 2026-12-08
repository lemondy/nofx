package api

import (
	"context"
	"errors"
	"math"
	"github.com/adshao/go-binance/v2/common"
	"nofx/fundsledger"
	"nofx/logger"
	"nofx/trader/types"
	"sync"
	"time"
)

const fundsStaleSnapshotAge = 15 * time.Minute

type fundsSyncState struct {
	mu        sync.Mutex
	last      time.Time
	warnings  map[string][]string
	retryFrom map[string]time.Time
	balances  map[string]*fundsledger.Snapshot
}

type fundsSyncAccount struct {
	exchangeID string
	traders    map[string]string
	stale      map[string]bool
}

type fundsBalanceReader interface {
	GetBalance() (map[string]interface{}, error)
}

func (s *Server) fundsSyncEntry(key string) *fundsSyncState {
	s.fundsSyncMu.Lock()
	defer s.fundsSyncMu.Unlock()
	if s.fundsSync == nil {
		s.fundsSync = map[string]*fundsSyncState{}
	}
	e := s.fundsSync[key]
	if e == nil {
		e = &fundsSyncState{
			warnings:  map[string][]string{},
			retryFrom: map[string]time.Time{},
			balances:  map[string]*fundsledger.Snapshot{},
		}
		s.fundsSync[key] = e
	}
	return e
}

// One mutex/throttle per owned exchange account, including both its spot and
// futures wallets. Only existing manager instances are used: loading traders
// here could set position mode or start unrelated exchange operations.
func (s *Server) syncFunds(ctx context.Context, userID string, account fundsSyncAccount, now time.Time) (map[string][]string, map[string]*fundsledger.Snapshot) {
	e := s.fundsSyncEntry(userID + "/" + account.exchangeID)
	return runFundsSyncWithBalances(e, account, now, func(kind, traderID string) []string {
		return s.syncFundsKind(ctx, account.exchangeID, kind, traderID, account.stale[kind], now, e)
	})
}

func runFundsSync(e *fundsSyncState, account fundsSyncAccount, now time.Time, read func(string, string) []string) map[string][]string {
	warnings, _ := runFundsSyncWithBalances(e, account, now, read)
	return warnings
}

func runFundsSyncWithBalances(e *fundsSyncState, account fundsSyncAccount, now time.Time, read func(string, string) []string) (map[string][]string, map[string]*fundsledger.Snapshot) {
	e.mu.Lock()
	defer e.mu.Unlock()
	if !e.last.IsZero() && now.Sub(e.last) < fundsStaleSnapshotAge {
		return copyFundsWarnings(e.warnings), copyFundsBalances(e.balances)
	}
	e.last = now
	for kind, traderID := range account.traders {
		e.warnings[kind] = read(kind, traderID)
	}
	// Return copies; the next request can update the cached maps concurrently.
	return copyFundsWarnings(e.warnings), copyFundsBalances(e.balances)
}

func (s *Server) syncFundsKind(ctx context.Context, exchangeID, kind, traderID string, stale bool, now time.Time, state *fundsSyncState) []string {
	if state.balances != nil && !stale {
		delete(state.balances, kind)
	}
	if s.traderManager == nil {
		return []string{"交易员实例未加载，无法读取交易所流水；转账回退到残差推断"}
	}
	at, err := s.traderManager.GetTrader(traderID)
	if err != nil {
		return []string{"交易员实例未加载，无法读取交易所流水；转账回退到残差推断"}
	}
	ut := at.GetUnderlyingTrader()
	incomeReader, _ := ut.(types.IncomeHistoryReader)
	balReader, _ := ut.(fundsBalanceReader)
	return s.syncFundsWallet(ctx, exchangeID, kind, stale, now, state, incomeReader, balReader)
}

func (s *Server) syncFundsWallet(ctx context.Context, exchangeID, kind string, stale bool, now time.Time, state *fundsSyncState, incomeReader types.IncomeHistoryReader, balReader fundsBalanceReader) []string {
	var warnings []string
	if incomeReader == nil {
		warnings = append(warnings, "交易所不支持读取收支/充提/划转历史；转账回退到残差推断")
	} else {
		warnings = append(warnings, s.readFundsIncome(ctx, exchangeID, kind, now, state, incomeReader)...)
	}
	if stale {
		if state.balances == nil {
			state.balances = map[string]*fundsledger.Snapshot{}
		}
		if balReader == nil {
			delete(state.balances, kind)
			warnings = append(warnings, "交易所不支持实时余额读取，权益暂按最后快照计算")
		} else if snap, warn := probeFundsBalance(balReader, now); warn != "" {
			delete(state.balances, kind)
			warnings = append(warnings, warn)
		} else {
			state.balances[kind] = snap
		}
	} else if state.balances != nil {
		delete(state.balances, kind)
	}
	return warnings
}

func probeFundsBalance(reader fundsBalanceReader, now time.Time) (*fundsledger.Snapshot, string) {
	bal, err := reader.GetBalance()
	if err != nil {
		logger.Warnf("Funds live balance probe failed: %v", err)
		return nil, "交易所当前余额读取失败，权益暂按最后快照计算"
	}
	equity, found := extractFirstNumeric(bal, "total_equity", "totalEquity", "totalWalletBalance", "wallet_balance", "totalEq", "balance")
	if !found {
		equity, found = extractFirstNumeric(bal, "available_balance", "availableBalance", "available")
	}
	if !found || math.IsNaN(equity) || math.IsInf(equity, 0) {
		return nil, "交易所返回余额缺少有效权益字段，权益暂按最后快照计算"
	}
	unrealized, unrFound := extractFirstNumeric(bal, "total_unrealized_profit", "totalUnrealizedProfit", "unrealized_pnl", "unrealizedPnL", "upl")
	if !unrFound || math.IsNaN(unrealized) || math.IsInf(unrealized, 0) {
		unrealized = 0
	}
	return &fundsledger.Snapshot{Time: now.UTC(), Equity: equity, Unrealized: unrealized}, ""
}

func (s *Server) readFundsIncome(ctx context.Context, exchangeID, kind string, now time.Time, state *fundsSyncState, reader types.IncomeHistoryReader) []string {
	latest, err := s.store.AccountIncome().LatestTimeForKind(exchangeID, kind)
	if err != nil {
		return []string{"收支流水同步游标读取失败，转账回退到残差推断"}
	}
	floor := now.AddDate(0, 0, -90)
	start := floor
	if latest > 0 {
		start = time.UnixMilli(latest).Add(-time.Hour)
		if start.Before(floor) {
			start = floor
		}
	}
	if retry := state.retryFrom[kind]; !retry.IsZero() && retry.Before(start) {
		start = retry
		if start.Before(floor) {
			start = floor
		}
	}
	readCtx, cancel := context.WithTimeout(ctx, 20*time.Second)
	defer cancel()
	records, readErr := reader.ReadIncomeHistory(readCtx, start, now)
	saveErr := s.store.AccountIncome().SaveForKind(exchangeID, kind, records)
	warnings := []string{}
	if kind == fundsledger.LiveFutures {
		warnings = append(warnings, "币安合约流水仅覆盖最近约三个月；更早历史按残差推断")
	}
	if err := errors.Join(readErr, saveErr); err != nil {
		logger.Warnf("Funds income sync incomplete (%s): %v", kind, err)
		state.retryFrom[kind] = start
		warning := "交易所收支历史同步失败或不完整，未覆盖部分按残差推断"
		if kind == fundsledger.LiveSpot {
			warning = "现货充值/提现/划转历史不可用或部分缺失（接口/权限/数据限制），未覆盖部分按残差推断"
		}
		var apiErr *common.APIError
		if errors.As(readErr, &apiErr) && (apiErr.Code == -2015 || apiErr.Code == -2014) {
			warning += "；币安拒绝 API Key、IP 白名单或历史读取权限"
		}
		if errors.Is(readErr, context.DeadlineExceeded) {
			warning += "；读取超时"
		}
		warnings = append(warnings, warning)
	} else {
		delete(state.retryFrom, kind)
	}
	return warnings
}

func copyFundsWarnings(in map[string][]string) map[string][]string {
	out := map[string][]string{}
	for k, v := range in {
		out[k] = append([]string{}, v...)
	}
	return out
}

func copyFundsBalances(in map[string]*fundsledger.Snapshot) map[string]*fundsledger.Snapshot {
	out := map[string]*fundsledger.Snapshot{}
	for k, v := range in {
		if v != nil {
			cp := *v
			out[k] = &cp
		}
	}
	return out
}
