# Pre-Registration: `crypto_llm` YAML S1 Study — Manipulation Credibility Gate (`K=12`, Type `B`) (2026-11-26)

- **Date**: `2026-11-26`
- **Track**: `crypto_llm`
- **Planned Ledger K**: `K = 12` (1 candidate arm; prior `crypto_llm` ledger has `K = 1..11`)
- **Change Type**: `B`（入场硬过滤）
- **Pre-Registration Status**: **FROZEN BEFORE COMPUTING ANY TRADE `R`, `net_pnl`, DELTA, `z`, OR PLACEBO STATISTIC.**
- **Git Baseline Commit**: `dc114ff6c3e86811960ff87788cc3cc28fc466ac`

---

## 1. Literature Origin, Orthogonal Mechanism & Pre-Check Facts

- **YAML Source**: [`ssrn/7270348.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7270348.yaml) (2026, *Trust-Aware Cooperative Multi-Agent Trading with Dynamic Risk Propagation under Market Manipulation*, PDF pp.8–11 Eq.(5)–(7), (12)–(16), (18), Algorithm 1).
- **Author Claim**: Combining rolling standardized return surprise $|Z_u|$ with single-bar relative volume spike $|\Delta V_u|$ into anomaly score $A_u = |Z_u| + |\Delta V_u|$, Sigmoid suspicion $S^{\text{sus}}_u$, causal EWMA $\hat{S}_u$, and credibility $R_u = 1 - \hat{S}_u$ suppresses manipulated/noisy bars when $R_u$ drops below threshold (`hold` override), reporting simulated Sharpe improvement (`1.05 -> 1.18`) and MaxDD reduction (`0.20 -> 0.16`).
- **System Alignment & Orthogonality**:
  - Current Go `kernel/volatile_gate.go` measures strictly price high-low range multiples vs trailing 24h median (`rollingRangeSpike`), without joint volume-spike surprise or normalized return-volatility surprise.
  - Strictly causal 1h OHLCV computation uses only closed bars (`close_time < entry_time_ms`) and therefore introduces **zero** data leakage.
- **Strictly Return-Blind S0 Metadata Facts Verified Prior to Pre-Registration**:
  - Canonical 7 `crypto_llm` traders in `data/data.db` (`mode=ro`) filtered to `entry_time <= 2026-11-18T23:00:00Z` (matching NAS MariaDB `crypto_klines` `1h` closed-bar horizon): **666** closed trades (`mac-nofx` + 6 paper traders) across **173** unique symbols.
  - Return-blind bar & quantile check on NAS `crypto_klines` `1h`: **666 / 666 (`100.0%`, `mask_coverage_error = 0.0000`)** trades covered with `>= 195` prior closed `1h` bars; empirical trigger rate `p(R_now <= P20_168h) = 128 / 666 (19.2%)` — well within valid `(0, 0.50]` bounds.

---

## 2. Frozen Dataset, Database Cutoff & Execution Constraints

- **Database**: `data/data.db` opened strictly read-only (`file:...?mode=ro`).
- **Trader Cohort** (resolved dynamically by exact `traders.name` in DB, matching `crypto_llm_cost_gating_study.py`):
  1. `mac-nofx`
  2. `因子 ensemble 参考字段-对照`
  3. `因子 ensemble 参考字段-候选`
  4. `提前减仓 0.8R（1/3）-候选`
  5. `提前减仓 0.8R（1/3）-对照`
  6. `C1 限价带宽入场（执行层）-候选`
  7. `C1 限价带宽入场（执行层）-对照`
- **Trade Extraction & Time Cutoff**:
  - Extracted strictly via `scripts/backtest/incremental_filter.py:read_closed_trades(connection, traders=tids, until=datetime(2026, 11, 18, 23, 0, 1, tzinfo=timezone.utc))`.
  - Records runtime SHA-256 of canonical sorted exported trade list (`trades_sha256`).
- **Market Data**:
  - NAS MariaDB `nofx.crypto_klines` (`market='binance_um'`, `interval='1h'`, via `scripts/backtest/nas_klines.fetch_crypto_bars(..., start='2026-08-15', end='2026-11-19', fmt='dict')`).
  - Causality invariant: for trade with `entry_time` in UTC milliseconds $T_{\text{entry}}$, only bars satisfying `int(bar["close_time"]) < T_entry` are visible (`bisect_right(close_times, T_entry - 1)`). Zero forming/future bars may enter.

---

## 3. Exact Mathematical Rule for H3 (`crypto-llm-yaml-credibility-gate-v1`, `K=12`)

1. **Bar Window Selection**: Let $\mathcal{B} = (b_0, \dots, b_{M-1})$ be the **trailing `195` strictly closed `1h` bars** prior to `entry_time` (i.e., `win = closed_bars[-195:]`).
   - Why fixed `195`: ensures 100% deterministic parity with Go live `1h` history floor (`calculateTimeframeSeries(..., 200)` keeps up to 200 bars; excluding forming bar yields $\ge 195$ closed bars).
   - If total closed bars `< 195` or any close price `<= 0` / non-finite, mark `covered = False` (`mask[trade_id] = False`, explicitly counted in `mask_missing` / `mask_coverage_error` if trade wasn't covered — specifically, omit uncovered trade IDs from `mask` dict so `incremental_filter.filter_statistics` enforces `mask_coverage_error <= 0.05` strictly!).
2. **Returns & Volume Change (Eq.2, Eq.7)**: For $u = 1, \dots, 194$:
   $$r_u = \ln\!\left(\frac{C_u}{C_{u-1}}\right), \qquad \Delta V_u = \frac{V_u - V_{u-1}}{V_{u-1} + 10^{-8}}$$
   (Let zero-indexed return array `rets` have length `194` where `rets[t]` corresponds to $r_{t+1}$, $t = 0, \dots, 193$.)
3. **24h Rolling Surprise, Anomaly & Sigmoid Suspicion (Eq.5–6, Eq.12–14)**:
   - For $t = 24, \dots, 193$ (yielding `170` time steps):
     $$\mu_t = \frac{1}{25}\sum_{j=t-24}^{t} \text{rets}[j], \qquad \sigma_t = \sqrt{\frac{1}{25}\sum_{j=t-24}^{t} (\text{rets}[j] - \mu_t)^2}$$
     $$Z_t = \frac{\text{rets}[t] - \mu_t}{\sigma_t + 10^{-8}}, \qquad A_t = |Z_t| + |\text{dv}[t]|, \qquad S_t^{\text{sus}} = \frac{1}{1 + \exp(-\min(A_t, 50.0))}$$
4. **Causal EWMA & Credibility Score (Eq.15–16)**:
   - Fixed smoothing $\alpha = 0.5$ (paper left $\alpha$ and $\tau_1$ undisclosed; frozen prior to test, not grid-searched):
     $$\hat{S}_{24} = S_{24}^{\text{sus}}, \qquad \hat{S}_t = 0.5\, S_t^{\text{sus}} + 0.5\, \hat{S}_{t-1} \quad (t = 25, \dots, 193), \qquad R_t = 1 - \hat{S}_t$$
   - Let `(R_{0}, ..., R_{169})` denote this `170`-element credibility trajectory.
5. **Causal Threshold Gate (Adapting Eq.18 for $\alpha=0.5$ Scale)**:
   - Paper Eq.(18) blocks trades when $R_{\text{now}} \le \tau_1$, noting mathematically in YAML caveats that $A_t \ge 0 \implies R_t \le 0.5$. Rather than guessing an arbitrary scalar $\tau_1$, use the asset's own strictly historical trailing `168h` (7-day) `20th` percentile:
     $$\text{drop} = \mathbb{I}\!\left\{ R_{\text{now}} \le Q_{0.20}\big(R_{1}, R_{2}, \dots, R_{168}\big) \right\}$$
     where $R_{\text{now}} = R_{169}$ is the latest closed hour credibility, and the quantile excludes $R_{\text{now}}$ itself (`hist = R[-169:-1]`, linear interpolation matching `numpy.quantile`).

---

## 4. Primary Statistics, Matched Placebo & Decision Gate

- **Evaluation Framework**: Exact `scripts/backtest/incremental_filter.py`:
  - `stats = incremental_filter.filter_statistics(trades, mask, seed=20261126, placebo_n=2000)`
  - `verdict = incremental_filter.decide_verdict(stats, k=12)`
- **Pre-Registered Decision Thresholds (`K = 12`)**:
  - Strong Bonferroni gate: $z_{12} = \Phi^{-1}(1 - 0.05 / (2 \times 12)) = 2.8653$.
  - `invalid`: `n < 100` OR `mask_coverage_error > 0.05` OR `p in {0, 1}` (does not consume K).
  - `fewer_trades`: `p > 0.50` OR (`placebo_pct < 0.90` AND `total_r_change > 0`).
  - `strong`: `dev_delta > 0` AND `holdout_delta > 0` AND `placebo_pct >= 0.90` AND `z >= 2.8653`.
  - `screen_pass`: `dev_delta > 0` AND `holdout_delta > 0` AND `placebo_pct >= 0.90` AND `1.0 <= z < 2.8653`.
  - `fail`: all other valid cases (`z < 1.0`, `dev_delta <= 0`, `holdout_delta <= 0`, or `placebo_pct < 0.90` with `total_r_change <= 0`).
- **Mandatory Honest Sensitivity & Diagnostic Breakdowns (Non-K)**:
  1. Sub-cohort split: `mac-nofx` (`n ~ 242`) alone vs `pooled_6_paper` (`n ~ 424`) alone;
  2. Direction split: `long` vs `short`;
  3. Threshold sensitivity description: `P15` (`Q_0.15`) and `P25` (`Q_0.25`) purely descriptive (may NOT replace `P20` verdict);
  4. Orthogonality check vs `gate_shadow_blocks` / existing `volatile_gate`.

---

## 5. Governance & Execution Boundary

- Read-only `data/data.db` & read-only NAS `crypto_klines`;
- Zero live config changes, zero order placement, zero post-result tuning;
- Honest ledger append via `evolution_ledger.append_event(..., track="crypto_llm", ...)` confirming `K = 12`;
- Sync research report to `web/src/constants/researchLog.ts` and `docs/research/quant-research-log.html`.
