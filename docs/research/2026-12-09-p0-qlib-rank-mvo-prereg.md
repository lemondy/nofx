# Pre-Registration: P0 Qlib Multi-Factor Upgrades — Learning-to-Rank (`LambdaRank`) & Convex Beta-Neutral L1-Turnover Portfolio Optimizer (`cvxpy`) S1 Study (2026-12-09)

> Frozen BEFORE executing any backtest, training any candidate ranking model, or computing any return, RankIC, Sharpe, MaxDD, turnover, or placebo statistic. Parameters and verdict rules below are immutable once hashed (`PREREG_SHA256`).

## 1. Motivation & Non-Duplication Audit

A full ledger audit (`data/evolution/ledger.jsonl`, `fq_us K=1..24`, `fq_crypto K=1..27`, `fq_hk K=1..4`) shows two untested structural weaknesses in the active Qlib multi-factor pipelines (`LinearModel` + stateless top/bottom 20% `invvol`):

1. **MSE Loss Mismatch (`H1a` / `H1b`)**: `qlib_worker.py`'s `LGBModel(loss='mse')` failed out-of-sample across all three markets (US `val_tradable RankIC = -0.00372`, Crypto `val_neutral RankIC = -0.00258`, HK `val_tradable ls_ret = -0.0744`) because regression MSE allocates gradient equally across the noisy middle 80% of cross-sections and gets distorted by extreme tail return outliers. Cross-sectional **Learning-to-Rank (`LGBMRanker` with `objective='lambdarank'`)** directly optimizes top/bottom quantile ordering (`ndcg`), and blending it 50/50 with `LinearModel(ridge)` combines linear global monotonicity with non-linear tail ranking without overlapping any previously rejected MSE GBDT/DEnsemble run.
2. **Heuristic Weighting Without Explicit Beta-Neutrality or Turnover Penalty (`H2`)**: `pipeline_lifecycle.py` builds `quant_targets_candidate.json` via stateless `Top/Bottom 20% + 1/σ` (`0.32–0.34` turnover per rebalance), imposing zero turnover damping and zero explicit market-beta neutrality constraint (`net beta` drifts, contributing to Crypto `val_raw ls_ret = -0.1611` vs `val_neutral +0.0004` when short exclusions or high-beta longs skew exposure). A causal **Convex MVO (`cvxpy`)** optimizer over normalized variance ($\tilde{\Sigma} = \tilde{\sigma}_m^2 \beta\beta^\top + \operatorname{diag}(\tilde{\sigma}_{\text{idio}}^2)$), L1 turnover penalty, and $|\beta^\top w| \le 0.05$ directly addresses beta drift and churn using identical `LinearModel` scores.

Explicitly **excluded** (already closed in ledger): `LGBModel(mse)` / `DEnsembleModel` fusion (`fq_us K=19`, `fq_hk K=1`), stateless `TopkDropout` on US (`fq_us K=22`), crypto short backfill (`fq_crypto K=26`), Blitz residual momentum (`fq_us K=12`), correlation decrowding (`fq_us K=13`), and size-tier splits.

---

## 2. Frozen Hypotheses, Tracks & Exact Parameter Grids

Total primary trials pre-registered: **9** (`fq_us`: `K=25, 26, 27`; `fq_crypto`: `K=28, 29, 30`; `fq_hk`: `K=5, 6, 7`), all logged to `data/evolution/ledger.jsonl`.

### H1 — Cross-Sectional `LambdaRank` (`H1a`) & `Linear + LambdaRank` 50/50 Blend (`H1b`)
- **Idea IDs & Tracks**:
  - `H1a` (`change_type="A"`, standalone `LGBMRanker`): `qlib-us-lambdarank-v1` (`fq_us K=25`), `qlib-crypto-lambdarank-v1` (`fq_crypto K=28`), `qlib-hk-lambdarank-v1` (`fq_hk K=5`).
  - `H1b` (`change_type="A"`, equal CS-zscore blend `0.5 * z(LinearModel) + 0.5 * z(LambdaRank)`): `qlib-us-lin-lambdarank-blend-v1` (`fq_us K=26`), `qlib-crypto-lin-lambdarank-blend-v1` (`fq_crypto K=29`), `qlib-hk-lin-lambdarank-blend-v1` (`fq_hk K=6`).
- **Baseline (`B_linear`)**: Current production `Qlib LinearModel(ridge)` (`us h=5 broad_to_tradable`, `crypto h=3`, `hk h=20`, `include_fundamentals=False`).
- **Fixed `LambdaRank` Specification (Zero Val Leakage)**:
  - Trained strictly inside `ds_inner` (`72%` inner train / purged `h+2` / `28%` inner valid), NEVER seeing `val` or `holdout` labels.
  - Per-date integer relevance labels `0..9` computed by ranking cross-sectional `y_neut` (within each date's masked finite names) into 10 equal decile bins (`floor(rank_pct * 10)` clipped to `[0, 9]`), grouped by date (`group` sizes).
  - Bagged over 2 seeds (`SEED`, `SEED + 17`), fixed hyperparameters: `objective='lambdarank'`, `label_gain=list(range(10))`, `ndcg_eval_at=[5, 10]`, `n_estimators=320`, `early_stopping_rounds=40`, `learning_rate=0.03`, `num_leaves=15`, `max_depth=4`, `colsample_bytree=0.65`, `subsample=0.80`, `subsample_freq=1`, `reg_alpha=2.0`, `reg_lambda=25.0`, `min_child_samples=35`, `random_state=s_i`.
  - Predictions cross-sectionally z-scored (`_cs_zscore_df`) per date before RankIC / portfolio construction.
- **Downstream Portfolio Control**: Baseline (`LinearModel`), `H1a`, and `H1b` use the **exact same** production stateless Top/Bottom 20% `invvol` target builder (`pipeline_lifecycle` logic: `us` 10L/10S + `0%/20%` stops, `hk` `leg_n=floor(0.2*N)` + no stop, `crypto` 20% + `ret7 < P90` + `listing >= 90d` + `20%/20%` stops + historical funding carry).
- **Random Control (`H1a`, `H1b`)**: `N = 20` cross-sectional random score placebos (`SEED = 20261209`) passed through the exact same target builder per market.

### H2 — Convex Beta-Neutral + L1-Turnover MVO Portfolio Optimizer (`cvxpy`)
- **Idea IDs & Tracks** (`change_type="B"`):
  - `fq-us-convex-mvo-v1` (`fq_us K=27`)
  - `fq-crypto-convex-mvo-v1` (`fq_crypto K=30`)
  - `fq-hk-convex-mvo-v1` (`fq_hk K=7`)
- **Entries**: Identical frozen `LinearModel(ridge)` scores as baseline (`same signal control`).
- **Baseline (`B_invvol`)**: Current production stateless Top/Bottom 20% `invvol` target weights.
- **Candidate (`C_convex_mvo`)**: At each rebalance date `t` using strictly causal data `<= t`:
  - Alpha vector $\alpha_i$: cross-sectional z-score of `LinearModel` prediction on eligible tradable assets, clipped to `[-3.0, 3.0]`.
  - Causal 60-day market beta $\beta_i$ (min 30 days, shrunk 50% toward 1.0 and clipped to `[-3.0, 3.0]`), causal 60-day market return variance $\sigma_m^2$, causal 30-day total return variance $\sigma_i^2$, and idiosyncratic variance $\sigma_{\text{idio}, i}^2 = \max(0.2 \sigma_i^2,\, \sigma_i^2 - \beta_i^2 \sigma_m^2)$.
  - Normalize risk scale by $s_0 = \operatorname{median}(\sigma_i^2) > 0$: $\tilde{\sigma}_m^2 = \sigma_m^2 / s_0$, $\tilde{\sigma}_{\text{idio}, i}^2 = \sigma_{\text{idio}, i}^2 / s_0$.
  - Solve convex QP on net sign-partitioned weights $w$ via `cvxpy` (`CLARABEL` with `SCS`/SLSQP fallback) so long and short sleeves cannot wash-cancel:
    $$\max_{w}\; \alpha^\top w - \frac{\lambda_{\text{risk}}}{2}\left[\tilde{\sigma}_m^2 (\beta^\top w)^2 + \sum_i \tilde{\sigma}_{\text{idio},i}^2 w_i^2\right] - \gamma_{\text{turn}} \sum_i |w_i - w_{i,\text{prev}}|$$
    subject to:
    - Sign partition: $0 \le w_i \le w_{\max,\text{long}}$ for $\alpha_i \ge 0$, $-w_{\max,\text{short}} \le w_i \le 0$ for $\alpha_i < 0 \land \text{can\_short}_i$ (with median fallback if either side has $<2$ names), $w_i = 0$ otherwise;
    - Exact leg gross: $\sum_{\text{long}} w_i = 0.50$, $\sum_{\text{short}} (-w_i) = 0.50$;
    - $|\beta^\top w| \le \beta_{\max} = 0.05$ (relaxed automatically to `0.15` then unconstrained only if infeasible on small universes);
    - `w_max` matches baseline `eff_max_name_weight` (`0.10` for US/Crypto; `min(0.25, 0.50 / leg_n)` for HK, floored at `0.50 / count + 1e-5` when side eligibility is narrow) and Crypto enforces identical short exclusions (`ret7 < P90`, `listing >= 90d`).
    - Weights with $|w_i| < 0.002$ are pruned and re-normalized to exact `+0.50 / -0.50` leg gross so dust positions do not churn orders.
  - Frozen hyperparameters: `LAMBDA_RISK = 1.0`, `GAMMA_TURN = 0.25`, `BETA_LIMIT = 0.05`, `MIN_WEIGHT_PRUNE = 0.002`.
- **Random Control (`H2`)**: `N = 20` matched random-alpha z-scores (`SEED = 20261209`) fed into the exact same `cvxpy` MVO solver per market.

---

## 3. Data Splits, Engine, Costs & Bias Disclosures

- **Splits**: Strictly `panel.make_splits(panels.mask.index, h, panels.windows)` `val` window per market (`us h=5`: `val=252`; `crypto h=3`: `val=365`; `hk h=20`: `val=252`). **`holdout` remains strictly SEALED and untouched across all three markets.**
- **Backtest Engine**: Exclusively `scripts/backtest/nt_engine.py` (`NautilusTrader 1.222.0` + `QuantStats 0.0.86`, `execution="next_open"`, `initial_capital=100_000.0`).
- **Costs & Overlays**:
  - `commission = 0.0005` (5 bps/side), `slippage = 0.0003` (3 bps/side).
  - `us`: `periods_per_year=252`, `PortfolioRiskOverlay(long_stop_pct=0.0, short_stop_pct=0.20)`.
  - `hk`: `periods_per_year=252`, `risk_overlay=None`.
  - `crypto`: `periods_per_year=365`, historical funding carry via `nt_engine.CarryConfig`, `PortfolioRiskOverlay(long_stop_pct=0.20, short_stop_pct=0.20)`.
- **Known Biases**: `us` (`bStock` + S&P 500) and `hk` (244 HKEX / 13 Binance perps) carry constituent survivorship bias; `val` windows have been examined in prior `K` experiments (`fq_us K=24`, `fq_crypto K=27`, `fq_hk K=4`), disclosed in full in `data/evolution/ledger.jsonl`.

---

## 4. Pre-Registered Verdict Rules

Evaluated strictly on the primary out-of-sample `VAL` window per `(track, hypothesis)`:

1. **`screen_pass`**:
   - Paired daily excess return `Δ(candidate - baseline) > 0` with week-clustered `z_week >= 1.65`;
   - `net_sharpe(candidate) > net_sharpe(baseline)` and `abs(max_drawdown(candidate)) <= 0.25` (or improves vs baseline if baseline > 0.25);
   - Candidate beats `>= 90%` (`placebo_p <= 0.10`) of matched random controls;
   - For `H1a`/`H1b`, `val_neutral RankIC > 0` (and for `us`, `val_tradable RankIC > 0` as well).
2. **`partial`**:
   - Positive `Δ(candidate - baseline) > 0` AND (`net_sharpe(candidate) > net_sharpe(baseline)` or lower MaxDD/turnover), OR for `H1` higher RankIC, but fails `z_week >= 1.65` or `placebo_p <= 0.10`.
3. **`fail`**:
   - `Δ <= 0` or `net_sharpe(candidate) <= net_sharpe(baseline)` (or for `H1`, `val_neutral RankIC <= 0`).

All 9 trials (including failures) will be recorded verbatim in `docs/research/2026-12-09-p0-qlib-rank-mvo-report.md`, `data/evolution/ledger.jsonl`, `web/src/constants/researchLog.ts`, and `docs/research/quant-research-log.html`. Formal live trading configs remain untouched.
