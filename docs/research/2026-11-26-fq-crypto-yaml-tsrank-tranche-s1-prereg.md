# Pre-Registration: `fq_crypto` YAML S1 Studies — Own-History TS-Rank (`K=17`) & Overlapping `h=3` Tranches (`K=18`) (2026-11-26)

- **Date**: `2026-11-26`
- **Track**: `fq_crypto`
- **Prior Ledger State**: `fq_crypto` has `K = 1..16` (16 S1 events, all `fail`); next planned K = `17` (**H1**) and `18` (**H2**).
- **Pre-Registration Status**: **FROZEN BEFORE ANY RETURN, SHARPE, IC, OR PLACEBO CALCULATION.** Neither candidate parameters nor split boundaries nor statistical gates may be modified after git commit.
- **Git Baseline Commit**: `dc114ff6c3e86811960ff87788cc3cc28fc466ac`
- **Frozen Factor Artefacts (SHA-256)**:
  - `data/factor_mining/crypto/zoo.json`: `306ad9a974766c9d58670214862b96550b641bb301aaac9fe0b1c4fd0d881c3f`
  - `data/factor_mining/crypto/ensemble.json`: `42dac1d083886de28044d5e79e1821bf52e62c4b15654c71087e05703ff1354c`
  - Active `h=3` ensemble (`ensemble.json -> horizons["3"]["factor_ids"]`): `['f_e09eaaab', 'f_0ce8b2ee']`, both with `direction = -1`.

---

## 1. Literature Source & Empirical Separation

Per `AGENTS.md` external quant research governance, literature claims are recorded strictly as hypotheses rather than verified evidence:

1. **H1 Source**: [`ssrn/7301919.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7301919.yaml) (Dhanya MD 2026, *Every Asset Its Own Benchmark: Market-Neutral Alpha in Perpetual Futures*, PDF p.8 §4.3 & p.10 Table 3).
   - *Author Claim*: Time-series own-history ranking $s^{\text{TS}}_{i,t}$ raises mean net Sharpe from `1.011` to `1.451` relative to cross-sectional ranking across 11 factors on 112 USDT perpetuals (`+0.440`, 9/11 improved; removing carry penalty `0.383 -> 0.648`, 8/11 improved).
   - *Known Caveats*: Paper's multi-factor book also relies on 5m/OI/long-short-ratio data unavailable in local `nofx` panels, undisclosed carry $\lambda$, and survivorship concerns. We **isolate strictly** the causal single-factor own-history ranking transform (`Type E`) on `nofx`'s already-frozen 2-factor `h=3` ensemble without adding any funding penalty (to avoid repeating rejected `K=8` funding exclusion).
2. **H2 Source**: [`ssrn/7115197.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7115197.yaml) (Kim & Lim 2026, *From Predictability to Tradability*, PDF pp.11–13 §2.3) + [`ssrn/7301919.yaml`](file:///Volumes/homes/liz/nofx_data/papers/yaml/ssrn/7301919.yaml) §4.6.
   - *Author Claim*: Horizon-matched daily overlapping tranche rebalancing ($h$ active tranches, net rebalance on open) reduces anchor-day luck and nets opposite-sign short-term noise.
   - *Hypothesis for `nofx`*: Replacing 3-day cliff rebalancing (`dates[::3]`) with zero-parameter `1/3` daily overlapping tranches (`Type C` execution/rebalance cadence) improves net risk-adjusted return after 5bp fee + 3bp slippage + 8h funding.

---

## 2. Frozen Dataset, Splits, Engine & Cost Parity

- **Data Source (Primary)**: Local `panel.load_panels("crypto", tier="all")` covering 100 Binance USDT-M perpetuals (`2019-09-08` .. `2026-11-24`, `2635` consecutive UTC days; daily OHLCV + 8h funding rates `panels.fields["funding"]`).
- **Frozen Split Boundaries** (exact `panel.make_splits(p.mask.index, h=3, windows=p.windows)`):
  - `val`: `2025-05-29` .. `2026-05-23` (`360` decision dates; bars trimmed `[2025-05-27 .. 2026-05-28]` so all `next_open` fills complete).
  - `holdout`: `2026-05-29` .. `2026-11-23` (`179` decision dates, truncated at `panels_max - 1d` so `2026-11-23` signals fill at `2026-11-24` open inside trimmed bars `[2026-05-27 .. 2026-11-24]`).
  - Both splits start independently at `$100,000.00` initial capital inside `nt_engine.py`.
- **Optional Non-K Parity Diagnostic**: `--nas-parity` flag cross-checks `B_S20`, H1, and H2 against NAS MariaDB `crypto_klines` (`1d`, capped `<= 2026-11-17` decision date / `2026-11-18` open).
- **Mandatory Unified Execution Engine**:
  - `scripts/backtest/nt_engine.py:run_portfolio` (**NautilusTrader 1.222.0** + **QuantStats 0.0.86**).
  - `market = "crypto"`, `execution = "next_open"`, `initial_capital = 100_000.0`, `commission = 0.0005` (5 bp/side), `slippage = 0.0003` (3 bp/side), `periods_per_year = 365`, `rf = 0.0`.
  - `carry = CarryConfig(market="crypto", funding_rates=panels.fields["funding"], default_funding_rate=0.0001, funding_multiplier=3.0)` (exact 8h perpetual funding settlements).
  - `risk_overlay = PortfolioRiskOverlay(long_stop_pct=0.20, short_stop_pct=0.20)` (fixed ±20% native `STOP_MARKET` stops, consistent with `K=16` preregistered `B_S20` baseline).

---

## 3. Exact Mathematical Definitions (Zero Post-Commit Tuning)

### Baseline `B_S20` (`ls_invvol_protected_v1_s20`)
- Frozen `h=3` signals via `ensemble.ensemble_scores(factors_h3, panels_obj)` (cross-sectional z-score per factor with `direction = -1`, equal-weighted mean).
- Every 3 calendar days inside each split (`dates[::3]`, phase 0), call exact `quant_targets.build_targets("crypto", snap, panels_obj, now=d + dt.timedelta(days=1))` (`ls_invvol_protected_v1`: top/bottom 20%, short exclusions `ret7 >= P90` & `<90d` listing, `1/vol30` water-fill capped at `0.10`, `0.50` long / `0.50` short gross).
- Fixed ±20% `STOP_MARKET`.

### Candidate H1 (`fq-crypto-yaml-ts-own-rank-v1`, Planned `K = 17`, Type `E`)
Changes **ONLY** the per-factor normalization prior to averaging (strictly causal `<= t`, zero extra parameters fitted on `val`/`holdout`):
1. For each frozen `h=3` factor $k \in \{\text{f\_e09eaaab}, \text{f\_0ce8b2ee}\}$:
   - Compute signed raw factor panel $g_{i,t}^{(k)} = d_k \cdot \text{evaluate\_expr}(\text{expr}_k, \text{panels.fields})$, masked to `NaN` wherever `~panels.mask`.
   - For asset $i$ at date index $t$: if $g_{i,t}^{(k)}$ is finite, extract its strictly prior trailing window $\mathcal{W}_{i,t} = \{\tau \in [t - 364,\, t - 1] : g_{i,\tau}^{(k)} \text{ is finite}\}$ (excluding day $t$ itself).
   - Require $n_{i,t} = |\mathcal{W}_{i,t}| \ge 182$; otherwise $s_{i,t}^{\text{TS},(k)} = \text{NaN}$.
   - Compute randomized-free mid-rank scaled strictly to $(-1, +1)$:
     $$r_{i,t}^{(k)} = \frac{\#\{\tau \in \mathcal{W}_{i,t} : g_{i,\tau}^{(k)} < g_{i,t}^{(k)}\} + 0.5\,\#\{\tau \in \mathcal{W}_{i,t} : g_{i,\tau}^{(k)} = g_{i,t}^{(k)}\} + 0.5}{n_{i,t} + 1}, \qquad s_{i,t}^{\text{TS},(k)} = 2\,(r_{i,t}^{(k)} - 0.5)$$
2. Composite H1 score at $(i, t)$ is the equal-weighted mean across available finite factors $k$ (`mean`, `min_count=1` only when at least one factor is finite, identical to `ensemble_scores` handling).
3. All downstream portfolio construction (`build_targets` at `dates[::3]`, top/bottom 20%, `ret7`/`90d` short guard, `1/vol30`, `0.10` cap, ±20% `STOP_MARKET`) is **bit-for-bit identical** to `B_S20`.

### Candidate H2 (`fq-crypto-yaml-overlapping-tranche-h3-v1`, Planned `K = 18`, Type `C`)
Changes **ONLY** rebalance execution cadence/netting from 3-day cliff (`dates[::3]`) to daily 3-day overlapping tranches (zero tuned parameters):
1. Using exact `B_S20` frozen `ensemble_scores`, compute the causal target weight dictionary $w^*(u)$ from `quant_targets.build_targets("crypto", snap_u, panels_obj, now=u + dt.timedelta(days=1))` for every date $u$ from `split_dates[0] - 2 days` through `split_dates[-1]` (warmup uses strictly causal historical snapshots `split_dates[0]-2d`, `split_dates[0]-1d`, zero future data).
2. For each day $d$ in `split_dates`, let $\mathcal{T}(d) = \{u \in [d-2\text{d}, d-1\text{d}, d] : \text{status}(u) == \text{"ok" and } w^*(u)\}$. If $\mathcal{T}(d)$ is non-empty, form daily net target weights:
   $$w_s^{\text{tranche}}(d) = \frac{1}{|\mathcal{T}(d)|} \sum_{u \in \mathcal{T}(d)} w_s^*(u), \qquad \text{rounded to 6 decimals (dropping zeros)}$$
3. Rebalance **daily** (`next_open`) through exact `nt_engine.py` with identical `commission=0.0005`, `slippage=0.0003`, 8h funding, and ±20% `STOP_MARKET` (no new cooldown, stop-scaling, or signal filters).

---

## 4. Matching Random Placebos & Pre-Registered Decision Gate

### 4.1 Matched Random Placebos (`n = 200` full `nt_engine.py` backtests each)
- **H1 Placebo (`SEED_H1 = 20261126`, `n = 200`)**:
  - On each rebalance date $d \in \text{dates}[::3]$, restrict `B_S20` and H1 scores to the exact eligible universe where both H1 (`>=182d`) and `B_S20` + `vol30 > 0` are finite. Compute cross-sectional percentile ranks $p_{\text{base}}(i)$ and $p_{\text{H1}}(i)$, and perturbation vector $\delta_p(i) = p_{\text{H1}}(i) - p_{\text{base}}(i)$.
  - For draw $m$, randomly permute $\delta_p$ across eligible symbols on each rebalance date, construct perturbed scores $s_{\text{rand}}(i) = p_{\text{base}}(i) + \delta_p(\pi_m(i))$, pass through `quant_targets.build_targets`, and run full `nt_engine.py` + `B_S20` risk overlay. Measures whether own-history ranking carries real directional ordering rather than mere rank-perturbation dispersion over `B_S20`.
- **H2 Placebo (`SEED_H2 = 20261127`, `n = 200`)**:
  - Preserves exact 3-tranche (`1/3`) smoothing mechanics, daily exposure, and baseline `dates[::3]` anchor tranche: for each non-anchor day $u \notin \text{dates}[::3]$, replace the symbols holding `w^*(u)` with uniformly sampled without-replacement symbols from that day's eligible symbol pool (keeping exact count and numeric weight values of longs and shorts), leaving anchor tranches $u \in \text{dates}[::3]$ **unchanged**. Form the 3-day tranche average and run full `nt_engine.py` + `B_S20` risk overlay. Tests whether intermediate-day signal ordering beats random daily smoothing around the `B_S20` anchor.

### 4.2 Decision Rules (Pre-Registered, Applied Independently to H1 `K=17` and H2 `K=18`)
- Bonferroni strong significance thresholds:
  - `K = 17` (**H1**): $z_{17} = \Phi^{-1}(1 - 0.05 / 34) \approx 2.9738$
  - `K = 18` (**H2**): $z_{18} = \Phi^{-1}(1 - 0.05 / 36) \approx 2.9913$
- Primary paired series: concatenated daily simple return differences $\Delta_t = r_{\text{cand},t} - r_{\text{base},t}$ across `val` (`359` return days) + `holdout` (`178` return days), with `z_stat = mean(Delta) / (sd(Delta, ddof=1) / sqrt(N))`, `val_delta = mean(Delta_val)`, `ho_delta = mean(Delta_ho)`, `placebo_pct = frac(placebo_mean_delta < cand_mean_delta)`.
- Also compute and disclose weekly-clustered `z_week` (`incremental_filter.weekly_statistics`) and Newey-West 3-lag `z_nw3`. **Execution Gate Safeguard**: if `z_stat >= 1.0` passes while `z_week < 1.0`, treat as split-metric escalation requiring re-plan before any code landing.
- Verdict assignment (via `ltw_crypto_study._compute_s1_verdict`, applied in strict order):
  1. `invalid` if data/backtest failed or candidate targets identically equal `B_S20` (`not counts_toward_k`);
  2. `fail` if `z_stat < 1.0` OR `val_delta <= 0.0` OR `ho_delta <= 0.0`;
  3. `fewer_trades` if `val_delta > 0`, `ho_delta > 0`, `z_stat >= 1.0`, AND `placebo_pct < 0.90`;
  4. `strong` if `val_delta > 0`, `ho_delta > 0`, `placebo_pct >= 0.90`, AND `z_stat >= z_K`;
  5. `screen_pass` if `val_delta > 0`, `ho_delta > 0`, `placebo_pct >= 0.90`, AND `1.0 <= z_stat < z_K`.

---

## 5. Companion Non-K Descriptive Diagnostics (Do Not Count Toward K)

1. **PR #121 Live Paper Overlay Sensitivity**: Evaluate H1 and H2 under both `ALL4_live_paper` (`regime_tilt=True, rolling_exit=True, vol_adaptive_stop=True, drawdown_scale=True`) and `ALL4_minus_vol_adaptive` (`vol_adaptive_stop=False`) to check whether any gain holds atop the active paper setup.
2. **All-3-Phase Anchor Comparison for H2**: Report `B_S20` across all 3 rebalance anchor offsets (`phase=0, 1, 2`), phase mean/spread, and compare H2 total return, Sharpe, MaxDD, commissions, funding paid, and fill count against the 3 phases.
3. **Turnover & Cost Attribution**: Report commission, 8h funding paid, annualized Sharpe/Sortino/Calmar (QuantStats), MaxDD, and stop count.

---

## 6. Known Biases & Governance

- **Survivorship Bias**: Local 100-coin panel reflects live surviving Binance USDT perpetuals; any S1 pass must pass prospective S2 paper pairing before promotion.
- **Repeated Split Inspection**: `val` and `holdout` have been observed across `K=1..16`; S1 is purely an offline screen.
- **No Production Edits**: Live configs, `data/data.db`, `scripts/factor_mining/evaluate.py`, and frozen historical scripts stay untouched; ledger events (`K=17`, `K=18`) are appended sequentially via `evolution_ledger.append_event`, and results are recorded honestly in `web/src/constants/researchLog.ts` and `docs/research/quant-research-log.html`.
