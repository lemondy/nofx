// fmprompt runs one factor-mining prompt against an AI model configured in NOFX's
// read-only SQLite database (default: the enabled system "openai" provider).
// It reuses NOFX's credential decryption and mcp provider registry without
// running migrations, touching live traders, or printing API keys.
package main

import (
	"context"
	"crypto/rand"
	"database/sql"
	"encoding/hex"
	"errors"
	"flag"
	"fmt"
	"io"
	"net/url"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"time"

	"nofx/crypto"
	"nofx/mcp"
	_ "nofx/mcp/provider"
	"nofx/store"

	"github.com/joho/godotenv"
	"gorm.io/driver/sqlite"
	"gorm.io/gorm"
	"gorm.io/gorm/logger"
)

type options struct {
	DB       string
	EnvFile  string
	Provider string
	ModelID  string
	UserID   string
	Prompt   string
	Out      string
	System   string
	Timeout  time.Duration
	Retries  int
	Stream   string
	DryRun   bool
}

type modelMeta struct {
	ID              string `gorm:"column:id"`
	UserID          string `gorm:"column:user_id"`
	Name            string `gorm:"column:name"`
	Provider        string `gorm:"column:provider"`
	Enabled         bool   `gorm:"column:enabled"`
	CustomAPIURL    string `gorm:"column:custom_api_url"`
	CustomModelName string `gorm:"column:custom_model_name"`
	UpdatedAt       string `gorm:"column:updated_at"`
	HasAPIKey       bool   `gorm:"column:has_api_key"`
}

type llmCaller interface {
	Call(ctx context.Context, systemPrompt, userPrompt string) (string, error)
}

type clientFactory func(db *gorm.DB, meta modelMeta, o options) (llmCaller, error)

type mcpCaller struct {
	client     mcp.AIClient
	contextual interface{ SetRequestContext(context.Context) }
}

func (c *mcpCaller) Call(ctx context.Context, systemPrompt, userPrompt string) (string, error) {
	c.contextual.SetRequestContext(ctx)
	return c.client.CallWithMessages(systemPrompt, userPrompt)
}

func main() {
	if err := cli(os.Args[1:], os.Stderr, nil); err != nil {
		fmt.Fprintln(os.Stderr, "fmprompt:", err)
		os.Exit(1)
	}
}

func envOrDefault(key, fallback string) string {
	if v := strings.TrimSpace(os.Getenv(key)); v != "" {
		return v
	}
	return fallback
}

func cli(args []string, w io.Writer, injected clientFactory) error {
	fs := flag.NewFlagSet("fmprompt", flag.ContinueOnError)
	fs.SetOutput(w)

	var o options
	fs.StringVar(&o.DB, "db", envOrDefault("NOFX_DB", "data/data.db"), "SQLite 数据库路径（只读）")
	fs.StringVar(&o.EnvFile, "env", "", "可选 .env 路径（默认尝试当前目录或数据库上级目录的 .env）")
	fs.StringVar(&o.Provider, "provider", envOrDefault("FM_LLM_PROVIDER", mcp.ProviderOpenAI), "系统 ai_models 的 provider 名称")
	fs.StringVar(&o.ModelID, "model-id", envOrDefault("FM_LLM_MODEL_ID", ""), "可选精确 ai_models.id 覆盖")
	fs.StringVar(&o.UserID, "user-id", envOrDefault("FM_LLM_USER_ID", ""), "可选 user_id 过滤")
	fs.StringVar(&o.Prompt, "prompt", "", "输入 prompt 文件路径")
	fs.StringVar(&o.Out, "out", "", "输出响应文件路径")
	fs.StringVar(&o.System, "system", "", "可选 system prompt（默认空，原样发送 prompt 文件）")
	fs.DurationVar(&o.Timeout, "timeout", 12*time.Minute, "单次模型请求超时")
	fs.IntVar(&o.Retries, "retries", 2, "可重试错误最大重试次数")
	fs.StringVar(&o.Stream, "stream", "auto", "是否启用流式响应：auto|true|false")
	fs.BoolVar(&o.DryRun, "dry-run", false, "仅解析并校验模型配置，不解密凭据或发起请求")

	if err := fs.Parse(args); err != nil {
		return err
	}
	if fs.NArg() != 0 {
		return fmt.Errorf("不接受位置参数: %v", fs.Args())
	}
	if o.Timeout <= 0 || o.Retries < 0 || o.Retries > 10 {
		return fmt.Errorf("timeout 必须大于 0 且 retries 需在 0..10 之间")
	}
	if !o.DryRun && (strings.TrimSpace(o.Prompt) == "" || strings.TrimSpace(o.Out) == "") {
		return fmt.Errorf("--prompt 与 --out 不能为空")
	}
	if o.Provider == "" && o.ModelID == "" {
		return fmt.Errorf("--provider 与 --model-id 不能同时为空")
	}
	if o.Stream != "auto" && o.Stream != "true" && o.Stream != "false" {
		return fmt.Errorf("--stream 必须为 auto、true 或 false")
	}

	db, err := openReadOnly(o.DB)
	if err != nil {
		return err
	}
	defer db.Close()

	gd, err := gorm.Open(
		sqlite.New(sqlite.Config{DriverName: "sqlite", Conn: db}),
		&gorm.Config{Logger: logger.Default.LogMode(logger.Silent)},
	)
	if err != nil {
		return err
	}

	meta, err := resolveModelMeta(gd, o.Provider, o.ModelID, o.UserID)
	if err != nil {
		return err
	}

	if o.DryRun {
		fmt.Fprintf(
			w,
			"[fmprompt] dry-run id=%s provider=%s model=%q endpoint=%q enabled=%t has_key=%t\n",
			meta.ID, meta.Provider, effectiveModelLabel(meta), sanitizeURL(meta.CustomAPIURL), meta.Enabled, meta.HasAPIKey,
		)
		return nil
	}

	promptBytes, err := os.ReadFile(o.Prompt)
	if err != nil {
		return fmt.Errorf("读取 prompt 失败: %w", err)
	}
	if strings.TrimSpace(string(promptBytes)) == "" {
		return fmt.Errorf("prompt 文件为空: %s", o.Prompt)
	}

	factory := injected
	if factory == nil {
		factory = realClientFactory
	}
	caller, err := factory(gd, meta, o)
	if err != nil {
		return err
	}

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt)
	defer stop()
	callCtx, cancel := context.WithTimeout(ctx, o.Timeout)
	defer cancel()

	t0 := time.Now()
	response, err := caller.Call(callCtx, o.System, string(promptBytes))
	if err != nil {
		return fmt.Errorf("模型调用失败 (%s / %s): %w", meta.Provider, effectiveModelLabel(meta), err)
	}
	if strings.TrimSpace(response) == "" {
		return fmt.Errorf("模型返回空响应 (%s / %s)", meta.Provider, effectiveModelLabel(meta))
	}

	if err := writeAtomicFile(o.Out, []byte(response)); err != nil {
		return fmt.Errorf("写入输出文件失败: %w", err)
	}

	fmt.Fprintf(
		w,
		"[fmprompt] ok id=%s provider=%s model=%q endpoint=%q bytes=%d elapsed=%s\n",
		meta.ID, meta.Provider, effectiveModelLabel(meta), sanitizeURL(meta.CustomAPIURL),
		len(response), time.Since(t0).Round(time.Millisecond),
	)
	return nil
}

func openReadOnly(path string) (*sql.DB, error) {
	abs, err := filepath.Abs(path)
	if err != nil {
		return nil, err
	}
	if _, statErr := os.Stat(abs); statErr != nil {
		return nil, fmt.Errorf("数据库文件不可用 %s: %w", abs, statErr)
	}
	uri := url.URL{Scheme: "file", Path: abs, RawQuery: "mode=ro"}
	db, err := sql.Open("sqlite", uri.String())
	if err != nil {
		return nil, err
	}
	db.SetMaxOpenConns(1)
	if err = db.Ping(); err != nil {
		db.Close()
		return nil, fmt.Errorf("只读打开数据库失败: %w", err)
	}
	return db, nil
}

func resolveModelMeta(gd *gorm.DB, provider, modelID, userID string) (modelMeta, error) {
	q := gd.Table("ai_models").Select(
		"id, user_id, name, provider, enabled, custom_api_url, custom_model_name, " +
			"COALESCE(CAST(updated_at AS TEXT), '') AS updated_at, trim(COALESCE(api_key, '')) != '' AS has_api_key",
	)
	if modelID != "" {
		q = q.Where("id = ?", modelID)
	} else {
		q = q.Where("lower(provider) = lower(?) AND enabled = 1 AND trim(COALESCE(api_key, '')) != ''", provider)
	}
	if userID != "" {
		q = q.Where("user_id = ?", userID)
	}
	var candidates []modelMeta
	if err := q.Order("updated_at DESC, id ASC").Find(&candidates).Error; err != nil {
		return modelMeta{}, fmt.Errorf("查询 ai_models 失败: %w", err)
	}
	if len(candidates) == 0 {
		if modelID != "" {
			return modelMeta{}, fmt.Errorf("未找到指定模型 id=%q", modelID)
		}
		return modelMeta{}, fmt.Errorf("系统配置中未找到已启用且含密钥的 provider=%q 模型", provider)
	}
	chosen := candidates[0]
	if !chosen.Enabled || !chosen.HasAPIKey {
		return modelMeta{}, fmt.Errorf("模型 id=%q 未启用或缺少 API key", chosen.ID)
	}
	return chosen, nil
}

func loadEnvForDB(envFile, dbPath string) {
	if envFile != "" {
		_ = godotenv.Load(envFile)
		return
	}
	_ = godotenv.Load()
	if strings.TrimSpace(os.Getenv(crypto.EnvDataEncryptionKey)) != "" {
		return
	}
	absDB, err := filepath.Abs(dbPath)
	if err != nil {
		return
	}
	for _, dir := range []string{filepath.Dir(absDB), filepath.Dir(filepath.Dir(absDB))} {
		cand := filepath.Join(dir, ".env")
		if _, err := os.Stat(cand); err == nil {
			_ = godotenv.Load(cand)
			if strings.TrimSpace(os.Getenv(crypto.EnvDataEncryptionKey)) != "" {
				return
			}
		}
	}
}

func realClientFactory(gd *gorm.DB, meta modelMeta, o options) (llmCaller, error) {
	loadEnvForDB(o.EnvFile, o.DB)
	cs, err := crypto.NewCryptoService()
	if err != nil {
		return nil, fmt.Errorf("初始化凭据解密失败: %w", err)
	}
	crypto.SetGlobalCryptoService(cs)

	model, err := store.NewAIModelStore(gd).GetByID(meta.ID)
	if err != nil {
		return nil, fmt.Errorf("加载系统模型 %s 失败: %w", meta.ID, err)
	}
	if !model.Enabled || strings.TrimSpace(string(model.APIKey)) == "" {
		return nil, fmt.Errorf("系统模型 %s 未启用或密钥为空", model.ID)
	}

	opts := []mcp.ClientOption{
		mcp.WithTimeout(o.Timeout),
		mcp.WithMaxRetries(o.Retries),
	}
	switch o.Stream {
	case "true":
		opts = append(opts, mcp.WithStreamDecisions(true))
	case "false":
		opts = append(opts, mcp.WithStreamDecisions(false))
	}

	client := mcp.NewAIClientByProvider(model.Provider, opts...)
	if client == nil {
		client = mcp.NewClient(opts...)
	}
	client.SetAPIKey(string(model.APIKey), model.CustomAPIURL, model.CustomModelName)
	client.SetTimeout(o.Timeout)

	contextual, ok := client.(interface{ SetRequestContext(context.Context) })
	if !ok {
		return nil, errors.New("模型客户端不支持超时上下文")
	}
	return &mcpCaller{client: client, contextual: contextual}, nil
}

func writeAtomicFile(dest string, data []byte) error {
	abs, err := filepath.Abs(dest)
	if err != nil {
		return err
	}
	dir := filepath.Dir(abs)
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return err
	}
	var suffix [6]byte
	if _, err := rand.Read(suffix[:]); err != nil {
		return err
	}
	tmp := filepath.Join(dir, fmt.Sprintf(".%s.%s.partial", filepath.Base(abs), hex.EncodeToString(suffix[:])))
	f, err := os.OpenFile(tmp, os.O_CREATE|os.O_WRONLY|os.O_EXCL, 0o600)
	if err != nil {
		return err
	}
	cleanup := true
	defer func() {
		if cleanup {
			_ = os.Remove(tmp)
		}
	}()
	if _, err := f.Write(data); err != nil {
		_ = f.Close()
		return err
	}
	if err := f.Sync(); err != nil {
		_ = f.Close()
		return err
	}
	if err := f.Close(); err != nil {
		return err
	}
	if err := os.Rename(tmp, abs); err != nil {
		return err
	}
	cleanup = false
	return nil
}

func effectiveModelLabel(meta modelMeta) string {
	if strings.TrimSpace(meta.CustomModelName) != "" {
		return meta.CustomModelName
	}
	return "(provider-default)"
}

func sanitizeURL(raw string) string {
	raw = strings.TrimSpace(raw)
	if raw == "" {
		return "(provider-default)"
	}
	u, err := url.Parse(raw)
	if err != nil {
		return "(invalid-url)"
	}
	u.User = nil
	u.RawQuery = ""
	u.Fragment = ""
	return u.String()
}
