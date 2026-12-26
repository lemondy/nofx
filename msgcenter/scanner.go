package msgcenter

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"

	"nofx/store"
)

const healthKeyPrefix = "health_scan:"

type dataMetaDoc struct {
	UpdatedAt string            `json:"updated_at"`
	OK        int               `json:"ok"`
	Failed    map[string]string `json:"failed"`
	Alt       *struct {
		OK     int               `json:"ok"`
		Failed map[string]string `json:"failed"`
	} `json:"alt"`
}

type quantTargetDoc struct {
	AsOf    string `json:"as_of"`
	Status  string `json:"status"`
	Reason  string `json:"reason"`
	Horizon int    `json:"horizon"`
}

type breakerAuditDoc struct {
	GeneratedAt string `json:"generated_at"`
	Markets     map[string]struct {
		Verdict           string  `json:"verdict"`
		ValNeutralIC      float64 `json:"val_neutral_ic"`
		ValNeutralNWT     float64 `json:"val_neutral_nw_t"`
		ValNeutralSharpe  float64 `json:"val_neutral_ls_sharpe"`
		Reason            string  `json:"reason"`
	} `json:"markets"`
}

// runHealthScan inspects data files, nightly logs, trader target freshness,
// factor_quant states, recent decision failures, and cache staleness.
// Missing conditions that were previously reported are auto-resolved.
func (s *Service) runHealthScan(ctx context.Context, now time.Time) (int, error) {
	if ctx.Err() != nil {
		return 0, ctx.Err()
	}
	active := make(map[string]struct{})
	emitted := 0
	emit := func(in store.SystemMessageInput) {
		in.Origin = store.MsgOriginHealthScan
		if in.OccurredAt.IsZero() {
			in.OccurredAt = now
		}
		active[in.DedupeKey] = struct{}{}
		if _, err := s.store.SystemMessage().Upsert(in); err == nil {
			emitted++
		}
	}

	fmRoot := strings.TrimSpace(os.Getenv("FACTOR_MINING_DIR"))
	if fmRoot == "" {
		fmRoot = filepath.Join(s.cfg.DataDir, "factor_mining")
	}

	s.scanDataMeta(fmRoot, now, emit)
	s.scanBreakerAudit(fmRoot, now, emit)
	s.scanNightlyLog(fmRoot, now, emit)
	s.scanCacheFiles(now, emit)
	s.scanTraders(fmRoot, now, emit)

	_, err := s.store.SystemMessage().AutoResolveMissingKeys(healthKeyPrefix, active, now)
	return emitted, err
}

func (s *Service) scanDataMeta(fmRoot string, now time.Time, emit func(store.SystemMessageInput)) {
	markets := []struct {
		label string
		rel   string
	}{
		{label: "crypto", rel: "crypto/data_meta.json"},
		{label: "crypto/ext", rel: "crypto/ext/data_meta.json"},
		{label: "us", rel: "us/data_meta.json"},
		{label: "hk", rel: "hk/data_meta.json"},
	}
	for _, m := range markets {
		path := filepath.Join(fmRoot, m.rel)
		raw, err := os.ReadFile(path)
		if err != nil {
			continue
		}
		var doc dataMetaDoc
		if err := json.Unmarshal(raw, &doc); err != nil {
			emit(store.SystemMessageInput{
				DedupeKey: healthKeyPrefix + "data_meta_corrupt:" + m.label,
				Category:  store.MsgCategoryFactorMining,
				Severity:  store.MsgSeverityError,
				Title:     fmt.Sprintf("因子元数据损坏：%s", m.label),
				Message:   fmt.Sprintf("%s 无法解析为 JSON。", m.rel),
				Detail:    err.Error(),
				Source:    "scanner:data_meta",
			})
			continue
		}
		if len(doc.Failed) > 0 {
			sev := store.MsgSeverityWarning
			total := doc.OK + len(doc.Failed)
			if total > 0 && float64(len(doc.Failed))/float64(total) >= 0.25 {
				sev = store.MsgSeverityError
			}
			keys := sortedMapKeys(doc.Failed)
			sample := formatMapSample(doc.Failed, keys, 8)
			emit(store.SystemMessageInput{
				DedupeKey: healthKeyPrefix + "data_meta_failed:" + m.label,
				Category:  store.MsgCategoryFactorMining,
				Severity:  sev,
				Title:     fmt.Sprintf("因子行情拉取存在失败：%s（%d 项）", m.label, len(doc.Failed)),
				Message:   fmt.Sprintf("更新于 %s，成功 %d，失败 %d。样本：%s", doc.UpdatedAt, doc.OK, len(doc.Failed), joinMax(keys, 6)),
				Detail:    sample,
				Source:    "scanner:" + m.rel,
			})
		}
		if doc.Alt != nil && len(doc.Alt.Failed) > 0 {
			sev := store.MsgSeverityWarning
			total := doc.Alt.OK + len(doc.Alt.Failed)
			if total > 0 && float64(len(doc.Alt.Failed))/float64(total) >= 0.25 {
				sev = store.MsgSeverityError
			}
			keys := sortedMapKeys(doc.Alt.Failed)
			sample := formatMapSample(doc.Alt.Failed, keys, 8)
			emit(store.SystemMessageInput{
				DedupeKey: healthKeyPrefix + "data_meta_alt_failed:" + m.label,
				Category:  store.MsgCategoryFunding,
				Severity:  sev,
				Title:     fmt.Sprintf("辅助数据拉取失败：%s（%d 项）", m.label, len(doc.Alt.Failed)),
				Message:   fmt.Sprintf("funding/premium 更新于 %s，成功 %d，失败 %d。样本：%s", doc.UpdatedAt, doc.Alt.OK, len(doc.Alt.Failed), joinMax(keys, 6)),
				Detail:    sample,
				Source:    "scanner:" + m.rel,
			})
		}
	}
}

func (s *Service) scanBreakerAudit(fmRoot string, now time.Time, emit func(store.SystemMessageInput)) {
	path := filepath.Join(fmRoot, "quant_breaker_audit.json")
	raw, err := os.ReadFile(path)
	if err != nil {
		return
	}
	var doc breakerAuditDoc
	if err := json.Unmarshal(raw, &doc); err != nil {
		return
	}
	for market, info := range doc.Markets {
		if strings.ToUpper(info.Verdict) != "BREAKER_KILLED" {
			continue
		}
		emit(store.SystemMessageInput{
			DedupeKey: healthKeyPrefix + "quant_breaker:" + market,
			Category:  store.MsgCategoryFactorMining,
			Severity:  store.MsgSeverityWarning,
			Title:     fmt.Sprintf("Qlib 候选模型熔断冻结：%s", market),
			Message:   fmt.Sprintf("verdict=BREAKER_KILLED (val_neutral_ic=%.5f, nw_t=%.3f, ls_sharpe=%.3f)，候选目标权重停止覆盖。", info.ValNeutralIC, info.ValNeutralNWT, info.ValNeutralSharpe),
			Detail:    fmt.Sprintf("generated_at=%s reason=%s", doc.GeneratedAt, info.Reason),
			Source:    "scanner:quant_breaker_audit.json",
		})
	}
}

func (s *Service) scanNightlyLog(fmRoot string, now time.Time, emit func(store.SystemMessageInput)) {
	path := filepath.Join(fmRoot, "nightly.log")
	f, err := os.Open(path)
	if err != nil {
		return
	}
	defer f.Close()
	stat, err := f.Stat()
	if err != nil || stat.Size() == 0 {
		return
	}
	// Only inspect recent tail (last 128 KiB) when the log was modified in last 36h.
	if now.Sub(stat.ModTime()) > 36*time.Hour {
		return
	}
	const maxTail = 128 * 1024
	if stat.Size() > maxTail {
		_, _ = f.Seek(stat.Size()-maxTail, io.SeekStart)
	}
	buf, err := io.ReadAll(io.LimitReader(f, maxTail))
	if err != nil {
		return
	}
	lines := strings.Split(string(buf), "\n")
	// Track only the latest run's notable warnings (scan from end of last market marker if present).
	patterns := []struct {
		key    string
		needle string
		title  string
		sev    string
	}{
		{key: "ext_skip", needle: "live score extension skipped:", title: "夜间加密扩展评分被跳过", sev: store.MsgSeverityWarning},
		{key: "preflight_failed", needle: "fetch preflight FAILED:", title: "夜间行情预检失败", sev: store.MsgSeverityError},
		{key: "targets_export_failed", needle: "quant_targets export failed", title: "夜间目标权重导出失败", sev: store.MsgSeverityError},
		{key: "qlib_skipped", needle: "qlib: skipped:", title: "夜间 Qlib 训练被跳过", sev: store.MsgSeverityWarning},
	}
	latest := make(map[string]string)
	for _, line := range lines {
		for _, p := range patterns {
			if strings.Contains(line, p.needle) {
				latest[p.key] = strings.TrimSpace(line)
			}
		}
	}
	for _, p := range patterns {
		if sample, ok := latest[p.key]; ok {
			emit(store.SystemMessageInput{
				DedupeKey: healthKeyPrefix + "nightly:" + p.key,
				Category:  store.MsgCategoryFactorMining,
				Severity:  p.sev,
				Title:     p.title,
				Message:   sample,
				Detail:    fmt.Sprintf("nightly.log updated %s\n%s", stat.ModTime().UTC().Format(time.RFC3339), sample),
				Source:    "scanner:nightly.log",
			})
		}
	}
}

func (s *Service) scanCacheFiles(now time.Time, emit func(store.SystemMessageInput)) {
	checks := []struct {
		file   string
		maxAge time.Duration
		label  string
	}{
		{file: "usstock_symbols.json", maxAge: 72 * time.Hour, label: "美股合约映射缓存"},
		{file: "bstock_spot_rules.json", maxAge: 7 * 24 * time.Hour, label: "美股现货规则缓存"},
		{file: "futures_exchange_info.json", maxAge: 7 * 24 * time.Hour, label: "合约交易规则缓存"},
		{file: "paper_exchange_info.json", maxAge: 7 * 24 * time.Hour, label: "模拟盘交易规则缓存"},
	}
	for _, c := range checks {
		path := filepath.Join(s.cfg.DataDir, "cache", c.file)
		stat, err := os.Stat(path)
		if err != nil {
			continue // optional cache if feature unused
		}
		age := now.Sub(stat.ModTime())
		if age > c.maxAge {
			emit(store.SystemMessageInput{
				DedupeKey: healthKeyPrefix + "cache_stale:" + c.file,
				Category:  store.MsgCategoryDataAnomaly,
				Severity:  store.MsgSeverityWarning,
				Title:     fmt.Sprintf("%s长时间未更新", c.label),
				Message:   fmt.Sprintf("%s 上次更新距今 %.1f 小时（阈值 %.0f 小时）。", c.file, age.Hours(), c.maxAge.Hours()),
				Detail:    fmt.Sprintf("mtime=%s", stat.ModTime().UTC().Format(time.RFC3339)),
				Source:    "scanner:cache",
			})
		}
	}
}

func (s *Service) scanTraders(fmRoot string, now time.Time, emit func(store.SystemMessageInput)) {
	traders, err := s.store.Trader().ListAll()
	if err != nil {
		return
	}
	todayUTC := time.Date(now.Year(), now.Month(), now.Day(), 0, 0, 0, 0, time.UTC)
	since24h := now.Add(-24 * time.Hour)

	for _, t := range traders {
		if !t.IsRunning {
			continue
		}

		// 1) Recent failed decisions in last 24h (AI timeout, missing data, etc.)
		recs, err := s.store.Decision().GetQualityRecordsSince(t.ID, since24h)
		if err == nil {
			failCount := 0
			var latestErr string
			var latestAt time.Time
			for _, r := range recs {
				if !r.Success {
					failCount++
					if r.Timestamp.After(latestAt) || latestAt.IsZero() {
						latestAt = r.Timestamp
						latestErr = strings.TrimSpace(r.ErrorMessage)
					}
				}
			}
			if failCount > 0 {
				cat := store.MsgCategoryTraderData
				lower := strings.ToLower(latestErr)
				if containsAnyLower(lower, "ai call", "llm", "completion", "timeout", "timed out", "rate limit", "429") {
					cat = store.MsgCategoryAICall
				}
				emit(store.SystemMessageInput{
					DedupeKey:  healthKeyPrefix + "decision_fail:" + t.ID,
					UserID:     t.UserID,
					Category:   cat,
					Severity:   store.MsgSeverityError,
					Title:      fmt.Sprintf("[%s] 近 24h 决策失败 %d 次", t.Name, failCount),
					Message:    truncateOneLine(latestErr, 220),
					Detail:     fmt.Sprintf("last_failed_at=%s\n%s", latestAt.UTC().Format(time.RFC3339), latestErr),
					Source:     "scanner:decision_records",
					TraderID:   t.ID,
					TraderName: t.Name,
				})
			}
		}

		// 2) Factor-quant targets freshness, gate block, halt, and retry state.
		cfg, err := s.store.Trader().GetFullConfig(t.UserID, t.ID)
		if err != nil || cfg == nil || cfg.Strategy == nil {
			continue
		}
		var sc store.StrategyConfig
		if err := json.Unmarshal([]byte(cfg.Strategy.Config), &sc); err != nil {
			continue
		}
		if sc.StrategyType != store.StrategyTypeFactorQuant || sc.FactorQuantConfig == nil {
			continue
		}
		fq := sc.FactorQuantConfig
		targetsPath := strings.TrimSpace(fq.TargetsPath)
		if targetsPath == "" {
			market := strings.TrimSpace(fq.Market)
			if market == "" {
				market = "crypto"
			}
			targetsPath = filepath.Join(fmRoot, market, "quant_targets.json")
		}
		raw, err := os.ReadFile(targetsPath)
		if err != nil {
			emit(store.SystemMessageInput{
				DedupeKey:  healthKeyPrefix + "targets_missing:" + t.ID,
				UserID:     t.UserID,
				Category:   store.MsgCategoryTraderData,
				Severity:   store.MsgSeverityError,
				Title:      fmt.Sprintf("[%s] 目标权重文件不可读", t.Name),
				Message:    fmt.Sprintf("无法读取 %s：%v", filepath.Base(targetsPath), err),
				Detail:     targetsPath,
				Source:     "scanner:factor_quant_targets",
				TraderID:   t.ID,
				TraderName: t.Name,
			})
		} else {
			var doc quantTargetDoc
			if err := json.Unmarshal(raw, &doc); err != nil {
				emit(store.SystemMessageInput{
					DedupeKey:  healthKeyPrefix + "targets_corrupt:" + t.ID,
					UserID:     t.UserID,
					Category:   store.MsgCategoryDataAnomaly,
					Severity:   store.MsgSeverityError,
					Title:      fmt.Sprintf("[%s] 目标权重文件解析失败", t.Name),
					Message:    fmt.Sprintf("%s JSON 解析异常", filepath.Base(targetsPath)),
					Detail:     err.Error(),
					Source:     "scanner:factor_quant_targets",
					TraderID:   t.ID,
					TraderName: t.Name,
				})
			} else {
				if doc.Status != "" && doc.Status != "ok" {
					emit(store.SystemMessageInput{
						DedupeKey:  healthKeyPrefix + "targets_status:" + t.ID,
						UserID:     t.UserID,
						Category:   store.MsgCategoryFactorMining,
						Severity:   store.MsgSeverityWarning,
						Title:      fmt.Sprintf("[%s] 目标权重未放行（%s）", t.Name, doc.Status),
						Message:    fmt.Sprintf("as_of=%s，reason=%s", doc.AsOf, doc.Reason),
						Detail:     targetsPath,
						Source:     "scanner:factor_quant_targets",
						TraderID:   t.ID,
						TraderName: t.Name,
					})
				}
				if doc.AsOf != "" {
					if asOfDay, err := time.Parse("2006-01-02", doc.AsOf); err == nil {
						ageDays := int(todayUTC.Sub(asOfDay).Hours() / 24)
						maxStale := fq.EffectiveMaxStaleDays(doc.Horizon)
						if ageDays > maxStale {
							emit(store.SystemMessageInput{
								DedupeKey:  healthKeyPrefix + "targets_stale:" + t.ID,
								UserID:     t.UserID,
								Category:   store.MsgCategoryDataAnomaly,
								Severity:   store.MsgSeverityWarning,
								Title:      fmt.Sprintf("[%s] 目标权重已过期（落后 %d 天）", t.Name, ageDays),
								Message:    fmt.Sprintf("as_of=%s 超过 max_stale_days=%d，文件=%s", doc.AsOf, maxStale, filepath.Base(targetsPath)),
								Detail:     targetsPath,
								Source:     "scanner:factor_quant_targets",
								TraderID:   t.ID,
								TraderName: t.Name,
							})
						}
					}
				}
			}
		}

		state, err := s.store.FactorQuant().Get(t.ID)
		if err == nil && state != nil {
			if strings.TrimSpace(state.HaltKind) != "" {
				emit(store.SystemMessageInput{
					DedupeKey:  healthKeyPrefix + "fq_halt:" + t.ID,
					UserID:     t.UserID,
					Category:   store.MsgCategoryRiskHalt,
					Severity:   store.MsgSeverityCritical,
					Title:      fmt.Sprintf("[%s] 触发风控暂停（%s）", t.Name, state.HaltKind),
					Message:    fmt.Sprintf("halt_day=%s，原因：%s", state.HaltDay, state.HaltReason),
					Detail:     fmt.Sprintf("halted_at=%d", state.HaltedAt),
					Source:     "scanner:factor_quant_state",
					TraderID:   t.ID,
					TraderName: t.Name,
				})
			}
			if state.RetryAttempts > 0 {
				emit(store.SystemMessageInput{
					DedupeKey:  healthKeyPrefix + "fq_retry:" + t.ID,
					UserID:     t.UserID,
					Category:   store.MsgCategoryTraderData,
					Severity:   store.MsgSeverityWarning,
					Title:      fmt.Sprintf("[%s] 调仓存在重试（%d 次）", t.Name, state.RetryAttempts),
					Message:    fmt.Sprintf("retry_as_of=%s，last_skip_key=%s", state.RetryAsOf, state.LastSkipKey),
					Source:     "scanner:factor_quant_state",
					TraderID:   t.ID,
					TraderName: t.Name,
				})
			}
		}
	}
}

func sortedMapKeys(m map[string]string) []string {
	keys := make([]string, 0, len(m))
	for k := range m {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	return keys
}

func joinMax(keys []string, maxN int) string {
	if len(keys) <= maxN {
		return strings.Join(keys, ", ")
	}
	return fmt.Sprintf("%s 等 %d 项", strings.Join(keys[:maxN], ", "), len(keys))
}

func formatMapSample(m map[string]string, keys []string, maxN int) string {
	n := len(keys)
	if n > maxN {
		n = maxN
	}
	var b strings.Builder
	for i := 0; i < n; i++ {
		if i > 0 {
			b.WriteByte('\n')
		}
		k := keys[i]
		b.WriteString(k)
		b.WriteString(": ")
		b.WriteString(m[k])
	}
	if len(keys) > maxN {
		fmt.Fprintf(&b, "\n... 共 %d 项", len(keys))
	}
	return b.String()
}

func truncateOneLine(s string, maxLen int) string {
	s = strings.Join(strings.Fields(s), " ")
	r := []rune(s)
	if len(r) <= maxLen {
		return s
	}
	return string(r[:maxLen]) + "…"
}
