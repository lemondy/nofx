package telegram

import (
	"context"
	"path/filepath"
	"testing"
	"time"

	"nofx/config"
	"nofx/store"
)

func TestResolveTokenEnvFallback(t *testing.T) {
	t.Setenv("TELEGRAM_BOT_TOKEN", "  env-token-123  ")
	st, err := store.New(filepath.Join(t.TempDir(), "test.db"))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = st.Close() })

	if got := resolveToken(&config.Config{}, st); got != "env-token-123" {
		t.Fatalf("expected env fallback token, got %q", got)
	}
	if err := st.TelegramConfig().SaveToken("db-token-456"); err != nil {
		t.Fatal(err)
	}
	if got := resolveToken(&config.Config{}, st); got != "db-token-456" {
		t.Fatalf("expected DB token precedence, got %q", got)
	}
}

func TestStartWithContextExitsOnCancel(t *testing.T) {
	t.Setenv("TELEGRAM_BOT_TOKEN", "")
	st, err := store.New(filepath.Join(t.TempDir(), "test.db"))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = st.Close() })

	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan struct{})
	go func() {
		defer close(done)
		StartWithContext(ctx, &config.Config{}, st, make(chan struct{}))
	}()

	time.Sleep(25 * time.Millisecond)
	cancel()

	select {
	case <-done:
	case <-time.After(2 * time.Second):
		t.Fatal("StartWithContext did not exit after context cancellation")
	}
}
