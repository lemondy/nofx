# Pre-Registration: US Live Baseline (`mom_ls_invvol_v1`) vs Qlib Multi-Factor (`base_180`) 8.5-Year Apples-to-Apples Comparison

- **Date**: 2026-12-19
- **Track & Planned K**: `fq_us` (current `K = 45` -> planned `K = 46, 47`, `K_increment = 2`)
- **Stage**: S1 Multi-Year Apples-to-Apples Head-to-Head (`scripts/backtest/nt_engine.py`, NautilusTrader 1.222.0 + QuantStats 0.0.86)
- **Motivation**: Per the user's explicit rule (`AGENTS.md`, 2026-12-19), **all baselines must match the strategy actually running live**. Inspecting `data/data.db` on 2026-12-19 confirms:
  - **`因子量化-美股（实盘）` (`03e23a06`)** runs `data/factor_mining/us/quant_targets.json` = **`mom_ls_invvol_v1`** (`20`-trading-day / `28`-calendar-day rebalance, `close[t-21]/close[t-252]-1`, top/bottom `20%`, `1/vol30` capped `0.10`/name, `0.50` long + `0.50` short gross, `long_stop_pct=0.20`, `short_stop_pct=0.20`, `drawdown_scale=true`, `rolling_exit=false`, `vol_adaptive_stop=false`, `allow_live=true`).
  - **`因子量化-美股-Qlib多因子（模拟）` (`90bf4b8a`)** runs `data/factor_mining/us/quant_targets_candidate.json` = **`base_180`** (`ON/ID + risk4` 180f Qlib `LinearModel` + Convex MVO, `horizon=5`, `long_stop_pct=0.0`, `short_stop_pct=0.20`, `drawdown_scale=false`, `rolling_exit=false`, `vol_adaptive_stop=false`).
  This study places both strategies on the **exact same** 8.5-year window (`2018-01-02 .. 2026-06-08`, `holdout 2026-06-18+` strictly sealed), costs, and NautilusTrader execution engine — plus a matched-risk comparison, a `drawdown_scale=false` pure-signal comparison, a 50/50 blend diagnostic, and a low-survivorship `us_broad` (~498 S&P 500 stocks) robustness check — to answer which strategy belongs in live trading.

---

## 1. Frozen Window, Universe, Costs & Reuse

- **Window**: `2018-01-02 .. 2026-06-08` (2,119 trading days, matching `us_sue4_walkforward_s1_study.py`).
  - `holdout` (`2026-06-18 .. 2026-12-16`) is **strictly sealed** and excluded from all training, scaling, evaluation, and backtests.
- **Primary Universe (Tradable bStock Parity)**: Exact `active_cols` produced by `us_sue4_walkforward_s1_study.build_extended_us_panels(root)` (Binance US bStock underlying equities minus `data_fetch.US_EXCLUDED`, backfilled `2014–2020` from NAS MariaDB `nofx.us_daily`). Both strategies trade the **exact same** set of stocks on every date.
  - Known bias explicitly disclosed: today's bStock universe carries strong winner/survivorship bias over `2018–2026` (applies equally to both strategies).
- **Robustness Universe (Low-Survivorship Broad S&P 500)**: Full `us_broad` + tradable panel (`~541` symbols, `93.2%` of active `2025–2026` S&P 500 constituents per `index_members/us.parquet`) over the identical `2018-01-02 .. 2026-06-08` window.
- **Costs & Execution**: `commission = 0.0005` (5 bps/fill), `slippage = 0.0003` (3 bps/fill), `next_open` fills via `scripts/backtest/nt_engine.py` (identical across every arm). Note: short borrow/funding fee = `0` in base run (conservative note: live bStock funding/carry can penalize higher-turnover / perpetual shorts equally).
- **Qlib Walk-Forward Scores**: Exact 8-fold rolling walk-forward (`2018 .. 2025-2026H1`, 3y trailing train + 5-day embargo) reused from `us_sue4_walkforward_s1_study.py` (`base_180` = Alpha158 + `ON/ID` + `risk4`, `LinearModel`, `SEED = 20261218`). Scores cached once to `data/factor_mining/us/wf_base180_oos_scores_2018_2026h1.npz` for future reuse against live baselines.

---

## 2. Exact Strategy Arms

### Primary Trials (Counted Toward `fq_us K = 46, 47`, vs `LIVE_EXACT`)
- **Baseline (`LIVE_EXACT`)**: `mom_ls_invvol_v1` (reusing `fq_us_momentum_study.build_features` / `decision_at` and `quant_targets._capped_invvol` with `0.50` gross/leg, `0.10` cap/name, `20`-trading-day rebalance, `min_eligible = 15`, `min_close = 5.0`, `min_median_dollar_volume = 10_000_000`, `long_stop=0.20`, `short_stop=0.20`, `drawdown_scale=True`).
- **Trial `H1` (`fq_us K=46`, `QLIB_PAPER_EXACT`)**: `base_180` (`h=5`, Convex MVO `lambda_risk=1.0, gamma_turn=0.25, beta_limit=0.05, max_name_weight=0.10`, `long_stop=0.0`, `short_stop=0.20`, `drawdown_scale=False`).
- **Trial `H2` (`fq_us K=47`, `QLIB_MATCHED_RISK`)**: `base_180` (`h=5`, Convex MVO, **matched live risk**: `long_stop=0.20`, `short_stop=0.20`, `drawdown_scale=True`).

### Non-K Diagnostics (Unbiased Mechanism & Robustness Checks)
1. **`LIVE_NO_DD`**: `mom_ls_invvol_v1` with `long_stop=0.20, short_stop=0.20, drawdown_scale=False` (strips cash-retreat distortion from `drawdown_scale=True`).
2. **`QLIB_MVO_NO_DD`**: `base_180` MVO with `long_stop=0.20, short_stop=0.20, drawdown_scale=False` (pure apples-to-apples vs `LIVE_NO_DD`).
3. **`QLIB_INVVOL_NO_DD`**: `base_180` InvVol (`0.50` gross/leg, `0.10` cap/name, `h=5`) with `long_stop=0.20, short_stop=0.20, drawdown_scale=False` (removes MVO difference).
4. **`LIVE_EXACT_UNIV90`**: `mom_ls_invvol_v1` on exact `us_momentum_universe.json` (minus excluded/no-perp per `usstock_symbols.json`) to verify zero drift from live `quant_targets.py`.
5. **`BLEND_50_50_NO_DD`**: 50% `LIVE_NO_DD` + 50% `QLIB_MVO_NO_DD` daily return mix + daily return correlation + Sharpe/MaxDD.
6. **`BROAD_S&P500` Check (`us_broad` ~541 stocks)**: `LIVE_BROAD_DD`, `LIVE_BROAD_NO_DD`, `QLIB_BROAD_MVO_NO_DD`, `QLIB_BROAD_INVVOL_NO_DD` (removes bStock winner-selection bias).
7. **`SPY` Buy & Hold**: passive market benchmark over `2018-01-02 .. 2026-06-08`.
8. **20 matched random-score MVO placebos** (`SEED = 20261219`, `long_stop=0.20, short_stop=0.20, drawdown_scale=True`) for `H2`.

---

## 3. Frozen Decision Rule (Answering "Should Live Switch From `mom_ls_invvol_v1` to `base_180`?")

For each primary trial (`H1`, `H2`) compared against **`LIVE_EXACT`**:
- **`screen_pass` (recommend advancing Qlib to S2-live evaluation / potential replacement)** requires ALL of:
  1. Full 8.5-year `total_return > LIVE_EXACT.total_return` AND `sharpe > LIVE_EXACT.sharpe`;
  2. `abs(max_drawdown) <= abs(LIVE_EXACT.max_drawdown) + 0.05` (no severe drawdown blow-up);
  3. Paired weekly excess return `mean_diff_bps > 0` AND `z_week >= 1.65`;
  4. Positive paired excess return in **at least 5 of 8 annual folds** (`2018 .. 2025-2026H1`);
  5. Also outperforms `LIVE_NO_DD` on Sharpe when `drawdown_scale=False` (proves gain is not an artifact of drawdown de-risking);
  6. For `H2`, `placebo_p <= 0.10`.
- **`partial`**: Beats `LIVE_EXACT` on either Sharpe or total return with `paired.mean_diff_bps > 0`, but fails `z_week >= 1.65`, fold consistency, or `LIVE_NO_DD` parity.
- **`fail`**: Fails to beat `LIVE_EXACT` (`paired.mean_diff_bps <= 0` or `sharpe <= LIVE_EXACT.sharpe`).

**Safety Boundary**: Read-only research study. Live trading configs (`data/data.db`) are **never** modified automatically regardless of verdict.
