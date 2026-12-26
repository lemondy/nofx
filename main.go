package main

import (
	"context"
	"errors"
	"net/http"
	"nofx/api"
	"nofx/auth"
	"nofx/config"
	"nofx/crypto"
	"nofx/logger"
	"nofx/manager"
	_ "nofx/mcp/provider"
	"nofx/msgcenter"
	"nofx/store"
	"nofx/telegram"
	notify "nofx/telegram/notify"

	"nofx/market/breakout"
	"nofx/provider/eqnnews"
	"nofx/provider/vergex"
	"nofx/telemetry"
	"os"
	"os/signal"
	"path/filepath"
	"syscall"
	"time"

	"github.com/google/uuid"
	"github.com/joho/godotenv"
	"nofx/provider/openbb"
)

func main() {
	// Load .env environment variables
	_ = godotenv.Load()

	// Initialize logger
	logger.Init(nil)

	logger.Info("╔════════════════════════════════════════════════════════════╗")
	logger.Info("║           🚀 NOFX - AI-Powered Trading System              ║")
	logger.Info("╚════════════════════════════════════════════════════════════╝")

	// Initialize global configuration (loaded from .env)
	config.Init()
	cfg := config.Get()
	logger.Info("✅ Configuration loaded")

	// Initialize encryption service BEFORE database (so EncryptedString can decrypt on read)
	logger.Info("🔐 Initializing encryption service...")
	cryptoService, err := crypto.NewCryptoService()
	if err != nil {
		logger.Fatalf("❌ Failed to initialize encryption service: %v", err)
	}
	crypto.SetGlobalCryptoService(cryptoService)
	logger.Info("✅ Encryption service initialized successfully")

	// Initialize database from configuration
	// For backward compatibility: command line arg overrides config (SQLite only)
	if len(os.Args) > 1 {
		cfg.DBPath = os.Args[1]
	}
	// Ensure data directory exists (for SQLite)
	if cfg.DBType == "sqlite" {
		if dir := filepath.Dir(cfg.DBPath); dir != "." {
			if err := os.MkdirAll(dir, 0755); err != nil {
				logger.Errorf("Failed to create data directory: %v", err)
			}
		}
	}

	logger.Infof("📋 Initializing database (%s)...", cfg.DBType)
	dbType := store.DBTypeSQLite
	if cfg.DBType == "postgres" {
		dbType = store.DBTypePostgres
	}
	st, err := store.NewWithConfig(store.DBConfig{
		Type:     dbType,
		Path:     cfg.DBPath,
		Host:     cfg.DBHost,
		Port:     cfg.DBPort,
		User:     cfg.DBUser,
		Password: cfg.DBPassword,
		DBName:   cfg.DBName,
		SSLMode:  cfg.DBSSLMode,
	})
	if err != nil {
		logger.Fatalf("❌ Failed to initialize database: %v", err)
	}
	defer st.Close()
	promptBackfillCtx, cancelPromptBackfill := context.WithCancel(context.Background())
	defer cancelPromptBackfill()
	st.Decision().StartSystemPromptBackfill(promptBackfillCtx)

	msgSvc := msgcenter.Start(st, msgcenter.Config{DataDir: "data"})
	defer msgSvc.Stop()

	// Initialize installation ID for experience improvement (anonymous statistics)
	initInstallationID(st)

	// Set JWT secret
	auth.SetJWTSecret(cfg.JWTSecret)
	auth.SetJWTTTL(cfg.JWTTTL)
	logger.Infof("🔑 JWT secret configured, login TTL: %v (JWT_TTL_HOURS)", cfg.JWTTTL)

	// WebSocket market monitor is NO LONGER USED
	// All K-line data now comes from CoinAnk API instead of Binance WebSocket cache
	// Commented out to reduce unnecessary connections:
	// go market.NewWSMonitor(150).Start(nil)
	// logger.Info("📊 WebSocket market monitor started")
	// time.Sleep(500 * time.Millisecond)
	logger.Info("📊 Using CoinAnk API for all market data (WebSocket cache disabled)")

	// Create TraderManager
	// OpenBB sidecar (user directive 2026-09-25): bring the local data
	// enrichment service up with the process. Fail-open — see EnsureSidecar.
	go openbb.EnsureSidecar()

	traderManager := manager.NewTraderManager()
	traderManager.SetStore(st)

	// Register signal handler early so SIGTERM/SIGINT works even during trader startup.
	quit := make(chan os.Signal, 2)
	signal.Notify(quit, syscall.SIGINT, syscall.SIGTERM)

	// Start API server immediately so /api/health and the Web UI become reachable
	// without waiting for all trader exchange syncs to finish.
	server := api.NewServer(traderManager, st, cryptoService, cfg.APIServerPort)
	server.SetMessageCenter(msgSvc)

	// Create hot-reload channel for Telegram bot; wire it to the API server
	// so that POST /api/telegram can trigger a bot restart when the token changes.
	telegramReloadCh := make(chan struct{}, 1)
	server.SetTelegramReloadCh(telegramReloadCh)

	go func() {
		if err := server.Start(); err != nil && !errors.Is(err, http.ErrServerClosed) {
			logger.Fatalf("❌ Failed to start API server: %v", err)
		}
	}()

	// Load all traders from database to memory asynchronously (may auto-start traders with IsRunning=true)
	loadCtx, cancelLoad := context.WithCancel(context.Background())
	defer cancelLoad()
	loadDone := make(chan struct{})
	go func() {
		defer close(loadDone)
		if err := traderManager.LoadTradersFromStoreContext(loadCtx, st); err != nil {
			logger.Errorf("❌ Failed to load traders: %v", err)
		}
	}()

	// Display loaded trader information
	traders, err := st.Trader().List("default")
	if err != nil {
		logger.Fatalf("❌ Failed to get trader list: %v", err)
	}

	logger.Info("🤖 AI Trader Configurations in Database:")
	if len(traders) == 0 {
		logger.Info("  (No trader configurations, please create via Web interface)")
	} else {
		for _, t := range traders {
			status := "❌ Stopped"
			if t.IsRunning {
				status = "✅ Running"
			}
			idShort := t.ID
			if len(idShort) > 8 {
				idShort = idShort[:8]
			}
			logger.Infof("  • %s [%s] %s - AI Model: %s, Exchange: %s",
				t.Name, idShort, status, t.AIModelID, t.ExchangeID)
		}
	}

	// Start Telegram bot (if DB token or TELEGRAM_BOT_TOKEN is configured)
	telegramCtx, cancelTelegram := context.WithCancel(context.Background())
	defer cancelTelegram()
	telegramDone := make(chan struct{})
	go func() {
		defer close(telegramDone)
		telegram.StartWithContext(telegramCtx, cfg, st, telegramReloadCh)
	}()

	// Trading event notifications (order fills, risk alerts) via Telegram
	notify.Init(st)

	// EquationNews public newswire -> Telegram alerts & event-driven AI cycles
	newsCtx, cancelNews := context.WithCancel(context.Background())
	defer cancelNews()
	newsDone := make(chan struct{})
	eqnnews.SetSignalConsumerCheck(traderManager.HasEqnNewsConsumers)
	unsubEqnNews := eqnnews.SubscribeSignals(func(events []eqnnews.SignalEvent) {
		traderManager.NotifyEqnNewsSignals(events)
	})
	defer unsubEqnNews()
	go func() {
		defer close(newsDone)
		eqnnews.Start(newsCtx, st)
	}()

	// Breakout/breakdown engine: refresh top signals every 5 minutes
	breakout.StartDefault()

	// Vergex headless relay: keep AI500/OI/NetFlow fresh via a real browser
	// (Cloudflare blocks backend direct requests). Disable: VERGEX_HEADLESS=off
	vergexCtx, cancelVergex := context.WithCancel(context.Background())
	defer cancelVergex()
	vergex.StartHeadlessRelay(vergexCtx, time.Minute)

	logger.Info("✅ System started successfully, waiting for trading commands...")
	logger.Info("📌 Tip: Use Ctrl+C to stop the system")

	<-quit
	logger.Info("📴 Shutdown signal received, closing system...")

	// Second Ctrl+C force-exits: a graceful shutdown can legitimately take a
	// few seconds (finishing order sync, closing DB), but the operator should
	// never be held hostage by one.
	go func() {
		<-quit
		logger.Warn("⛔ Forced exit (second interrupt)")
		os.Exit(130)
	}()

	cancelLoad()
	if err := server.Shutdown(); err != nil {
		logger.Warnf("API shutdown: %v", err)
	}

	// Wait for any in-progress trader loading iteration to finish before StopAll.
	<-loadDone

	// AI calls are canceled by SignalStop; complete cancellation/receipt work
	// before exiting. A second interrupt remains the explicit forced-exit escape.
	cancelTelegram()
	cancelNews()
	cancelVergex()
	traderManager.StopAll()

	// Stop background engines
	breakout.DefaultScheduler().Stop()

	// Wait for DB-touching background loops to finish before deferred st.Close().
	<-newsDone
	<-telegramDone

	logger.Info("✅ System shutdown completed; any unconfirmed orders were reported and retained for recovery")
}

// initInstallationID initializes the anonymous installation ID for experience improvement
// This ID is persisted in database and used for anonymous usage statistics
func initInstallationID(st *store.Store) {
	const key = "installation_id"

	// Try to load from database
	installationID, err := st.GetSystemConfig(key)
	if err != nil {
		logger.Warnf("⚠️ Failed to load installation ID: %v", err)
	}

	// Generate new ID if not exists
	if installationID == "" {
		installationID = uuid.New().String()
		if err := st.SetSystemConfig(key, installationID); err != nil {
			logger.Warnf("⚠️ Failed to save installation ID: %v", err)
		}
		logger.Infof("📊 Generated new installation ID: %s", installationID[:8]+"...")
	}

	// Set installation ID in experience module
	telemetry.SetInstallationID(installationID)
}
