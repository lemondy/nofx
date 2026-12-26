package msgcenter

import (
	"context"
	"os"
	"path/filepath"
	"testing"
	"time"

	"nofx/store"

	"github.com/sirupsen/logrus"
)

func TestClassifyLog(t *testing.T) {
	cases := []struct {
		name     string
		level    logrus.Level
		msg      string
		wantOK   bool
		wantCat  string
		wantSev  string
		wantSym  string
		wantTr   string
		wantKey  string
	}{
		{
			name:   "skip normal OI filter",
			level:  logrus.InfoLevel,
			msg:    "⚠️  TENCENTUSDT OI value too low (3.92M USD < 8.0M), skipping coin",
			wantOK: false,
		},
		{
			name:    "collapse CoinAnk fallback to single info key",
			level:   logrus.InfoLevel,
			msg:     "🔁 TENCENTUSDT 1h klines: CoinAnk unavailable (invalid character '<') — Binance direct fallback",
			wantOK:  true,
			wantCat: store.MsgCategoryMarketSource,
			wantSev: store.MsgSeverityInfo,
			wantSym: "TENCENTUSDT",
			wantKey: "runtime:coinank_fallback",
		},
		{
			name:    "funding 403 error extracts trader and symbol",
			level:   logrus.WarnLevel,
			msg:     "⚠️ [因子量化-美股（程序化模拟）] factor_quant 空头资金费结算失败 PDDBUSDT：binance fundingRate api returned status 403: <html>",
			wantOK:  true,
			wantCat: store.MsgCategoryFunding,
			wantSev: store.MsgSeverityError,
			wantSym: "PDDBUSDT",
			wantTr:  "因子量化-美股（程序化模拟）",
		},
		{
			name:    "insufficient timestamped price history",
			level:   logrus.InfoLevel,
			msg:     "⚠️  Failed to fetch quantitative data for KUAISHOUUSDT: insufficient timestamped price history for KUAISHOUUSDT",
			wantOK:  true,
			wantCat: store.MsgCategoryTraderData,
			wantSev: store.MsgSeverityWarning,
			wantSym: "KUAISHOUUSDT",
		},
		{
			name:    "empty Yahoo data_through",
			level:   logrus.InfoLevel,
			msg:     "🔭 scan BRKBBUSDT source=yahoo data_through= required=2026-12-24",
			wantOK:  true,
			wantCat: store.MsgCategoryDataAnomaly,
			wantSev: store.MsgSeverityWarning,
			wantSym: "BRKBBUSDT",
		},
		{
			name:    "AI timeout",
			level:   logrus.InfoLevel,
			msg:     "[美股做空模拟-候选] [PAPER] AI call failed: dial tcp 192.168.50.165:3425: connect: operation timed out",
			wantOK:  true,
			wantCat: store.MsgCategoryAICall,
			wantSev: store.MsgSeverityError,
			wantTr:  "美股做空模拟-候选",
		},
		{
			name:   "ignore normal info line",
			level:  logrus.InfoLevel,
			msg:    "📊 Binance OI ranking (1h): top 20 / low 20 from 120 symbols",
			wantOK: false,
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			got, ok := ClassifyLog(tc.level, "test/file.go:10", tc.msg)
			if ok != tc.wantOK {
				t.Fatalf("ok=%v want %v (got=%+v)", ok, tc.wantOK, got)
			}
			if !ok {
				return
			}
			if got.Category != tc.wantCat || got.Severity != tc.wantSev {
				t.Fatalf("cat/sev=%s/%s want %s/%s", got.Category, got.Severity, tc.wantCat, tc.wantSev)
			}
			if tc.wantSym != "" && got.Symbol != tc.wantSym {
				t.Fatalf("symbol=%q want %q", got.Symbol, tc.wantSym)
			}
			if tc.wantTr != "" && got.TraderName != tc.wantTr {
				t.Fatalf("trader=%q want %q", got.TraderName, tc.wantTr)
			}
			if tc.wantKey != "" && got.DedupeKey != tc.wantKey {
				t.Fatalf("key=%q want %q", got.DedupeKey, tc.wantKey)
			}
		})
	}
}

func TestHealthScanAndAutoResolve(t *testing.T) {
	dir := t.TempDir()
	st, err := store.New(filepath.Join(dir, "test.db"))
	if err != nil {
		t.Fatalf("open store: %v", err)
	}
	defer st.Close()

	fmUS := filepath.Join(dir, "factor_mining", "us")
	if err := os.MkdirAll(fmUS, 0755); err != nil {
		t.Fatal(err)
	}
	metaPath := filepath.Join(fmUS, "data_meta.json")
	if err := os.WriteFile(metaPath, []byte(`{"updated_at":"2026-12-26T01:00:00Z","ok":90,"failed":{"MEITUAN":"404"}}`), 0644); err != nil {
		t.Fatal(err)
	}
	auditPath := filepath.Join(dir, "factor_mining", "quant_breaker_audit.json")
	if err := os.WriteFile(auditPath, []byte(`{"generated_at":"2026-12-26T01:00:00Z","markets":{"hk":{"verdict":"BREAKER_KILLED","val_neutral_ic":0.01,"val_neutral_nw_t":1.2,"val_neutral_ls_sharpe":-1.0}}}`), 0644); err != nil {
		t.Fatal(err)
	}

	svc := &Service{store: st, cfg: Config{DataDir: dir, ScanCooldown: time.Second}, traderMap: map[string]traderMeta{}}
	t.Setenv("FACTOR_MINING_DIR", filepath.Join(dir, "factor_mining"))

	if _, err := svc.runHealthScan(context.Background(), time.Now().UTC()); err != nil {
		t.Fatalf("scan 1: %v", err)
	}
	items, total, err := st.SystemMessage().List(store.SystemMessageFilter{UserID: "u1", Status: "active"})
	if err != nil || total != 2 {
		t.Fatalf("expected 2 active scan alerts, got total=%d items=%+v err=%v", total, items, err)
	}

	// Fix data_meta failures -> second scan must auto-resolve data_meta alert while keeping breaker alert.
	if err := os.WriteFile(metaPath, []byte(`{"updated_at":"2026-12-26T02:00:00Z","ok":90,"failed":{}}`), 0644); err != nil {
		t.Fatal(err)
	}
	if _, err := svc.runHealthScan(context.Background(), time.Now().UTC()); err != nil {
		t.Fatalf("scan 2: %v", err)
	}
	items, total, err = st.SystemMessage().List(store.SystemMessageFilter{UserID: "u1", Status: "active"})
	if err != nil || total != 1 || items[0].DedupeKey != "health_scan:quant_breaker:hk" {
		t.Fatalf("expected only quant_breaker active, got total=%d items=%+v err=%v", total, items, err)
	}
}
