package main

import (
	"bytes"
	"context"
	"database/sql"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"gorm.io/gorm"
)

type stubCaller struct {
	reply      string
	err        error
	gotSystem  string
	gotPrompt  string
	calledWith *modelMeta
}

func (s *stubCaller) Call(_ context.Context, systemPrompt, userPrompt string) (string, error) {
	s.gotSystem = systemPrompt
	s.gotPrompt = userPrompt
	if s.err != nil {
		return "", s.err
	}
	return s.reply, nil
}

func makeTestDB(t *testing.T) string {
	t.Helper()
	path := filepath.Join(t.TempDir(), "data.db")
	db, err := sql.Open("sqlite", path)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()

	stmts := []string{
		`CREATE TABLE ai_models (
			id TEXT PRIMARY KEY,
			user_id TEXT NOT NULL,
			name TEXT NOT NULL,
			provider TEXT NOT NULL,
			enabled NUMERIC DEFAULT 0,
			api_key TEXT DEFAULT '',
			custom_api_url TEXT DEFAULT '',
			custom_model_name TEXT DEFAULT '',
			updated_at TEXT DEFAULT ''
		)`,
		`INSERT INTO ai_models VALUES ('u1_deepseek', 'u1', 'DeepSeek AI', 'deepseek', 1, 'ENC:v1:ds', 'https://api.deepseek.com', 'deepseek-chat', '2026-11-15 00:00:00+00:00')`,
		`INSERT INTO ai_models VALUES ('u1_openai_disabled', 'u1', 'openai off', 'openai', 0, 'ENC:v1:off', 'http://192.168.50.165:3425/v1', 'old-off', '2026-11-20 00:00:00+00:00')`,
		`INSERT INTO ai_models VALUES ('u1_openai_nokey', 'u1', 'openai empty', 'openai', 1, '   ', 'http://192.168.50.165:3425/v1', 'no-key', '2026-11-21 00:00:00+00:00')`,
		`INSERT INTO ai_models VALUES ('u1_openai_old', 'u1', 'openai old', 'openai', 1, 'ENC:v1:old', 'http://192.168.50.10:3425/v1', 'group/old', '2026-10-01 00:00:00+00:00')`,
		`INSERT INTO ai_models VALUES ('u1_openai', 'u1', 'openai AI', 'openai', 1, 'ENC:v1:new', 'http://user:secret@192.168.50.165:3425/v1?token=leak', 'group/nofx-decision', '2026-11-14 15:21:11+00:00')`,
		`INSERT INTO ai_models VALUES ('u2_openai', 'u2', 'openai u2', 'openai', 1, 'ENC:v1:u2', 'http://192.168.50.166:3425/v1', 'gpt-u2', '2026-11-10 00:00:00+00:00')`,
	}
	for _, q := range stmts {
		if _, err := db.Exec(q); err != nil {
			t.Fatalf("exec %s: %v", q, err)
		}
	}
	return path
}

func TestDryRunResolvesEnabledOpenAIWithoutDecryptingAndSanitizesURL(t *testing.T) {
	dbPath := makeTestDB(t)
	var log bytes.Buffer
	factory := func(_ *gorm.DB, _ modelMeta, _ options) (llmCaller, error) {
		t.Fatal("dry-run must not initialize client")
		return nil, nil
	}

	if err := cli([]string{"--db", dbPath, "--provider", "openai", "--dry-run"}, &log, factory); err != nil {
		t.Fatalf("dry-run failed: %v", err)
	}
	out := log.String()
	if !strings.Contains(out, "id=u1_openai") || !strings.Contains(out, `model="group/nofx-decision"`) {
		t.Fatalf("unexpected dry-run log: %s", out)
	}
	if strings.Contains(out, "secret") || strings.Contains(out, "token=leak") {
		t.Fatalf("sanitized endpoint leaked credentials: %s", out)
	}
	if !strings.Contains(out, `endpoint="http://192.168.50.165:3425/v1"`) {
		t.Fatalf("expected sanitized endpoint, got: %s", out)
	}

	log.Reset()
	if err := cli([]string{"--db", dbPath, "--provider", "openai", "--user-id", "u2", "--dry-run"}, &log, factory); err != nil {
		t.Fatalf("dry-run user-id failed: %v", err)
	}
	if !strings.Contains(log.String(), "id=u2_openai") {
		t.Fatalf("expected u2_openai, got: %s", log.String())
	}

	if err := cli([]string{"--db", dbPath, "--model-id", "u1_openai_disabled", "--dry-run"}, &log, factory); err == nil {
		t.Fatal("expected disabled model-id to fail")
	}
	if err := cli([]string{"--db", dbPath, "--model-id", "u1_openai_nokey", "--dry-run"}, &log, factory); err == nil {
		t.Fatal("expected empty api_key model-id to fail")
	}
	if err := cli([]string{"--db", dbPath, "--provider", "grok", "--dry-run"}, &log, factory); err == nil {
		t.Fatal("expected missing provider to fail")
	}
}

func TestCLIWritesAtomicOutputAndRejectsBlankResponse(t *testing.T) {
	dbPath := makeTestDB(t)
	tmp := t.TempDir()
	promptPath := filepath.Join(tmp, "prompt.md")
	outPath := filepath.Join(tmp, "nested", "out.md")

	if err := writeAtomicFile(promptPath, []byte(`请输出 ["Mean($close,5)"]`)); err != nil {
		t.Fatal(err)
	}

	caller := &stubCaller{reply: `["Mean($close,5)", "CSRank($ret)"]`}
	var log bytes.Buffer
	factory := func(_ *gorm.DB, meta modelMeta, _ options) (llmCaller, error) {
		caller.calledWith = &meta
		return caller, nil
	}

	if err := cli([]string{"--db", dbPath, "--prompt", promptPath, "--out", outPath}, &log, factory); err != nil {
		t.Fatalf("cli execution failed: %v", err)
	}
	if caller.calledWith == nil || caller.calledWith.ID != "u1_openai" {
		t.Fatalf("unexpected resolved meta: %+v", caller.calledWith)
	}
	if caller.gotPrompt != `请输出 ["Mean($close,5)"]` {
		t.Fatalf("prompt mismatch: %q", caller.gotPrompt)
	}
	gotBytes, err := os.ReadFile(outPath)
	if err != nil {
		t.Fatalf("read output: %v", err)
	}
	if string(gotBytes) != caller.reply {
		t.Fatalf("output content mismatch: %q != %q", string(gotBytes), caller.reply)
	}
	partials, err := filepath.Glob(filepath.Join(filepath.Dir(outPath), "*.partial"))
	if err != nil || len(partials) != 0 {
		t.Fatalf("unexpected partial files remaining: %v (err=%v)", partials, err)
	}

	badCaller := &stubCaller{reply: "   \n  "}
	outEmpty := filepath.Join(tmp, "empty_out.md")
	err = cli([]string{"--db", dbPath, "--prompt", promptPath, "--out", outEmpty}, &log, func(_ *gorm.DB, _ modelMeta, _ options) (llmCaller, error) {
		return badCaller, nil
	})
	if err == nil {
		t.Fatal("expected blank response error")
	}
	if _, statErr := os.Stat(outEmpty); !os.IsNotExist(statErr) {
		t.Fatalf("blank response must not leave output file %s", outEmpty)
	}
}
