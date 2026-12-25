# Pre-Registration: DBMF Hedge Fund Replication (60-Day Rolling Ridge) & 60/40 Crisis-Alpha Blend (S1, 2019–2026H1)

- **Date**: 2026-12-24
- **Track & Planned K**: `fq_us` (current `K = 60` -> planned `K = 61, 62, 63, 64`, `K_increment = 4`)
- **Stage**: S1 Offline Screening (`scripts/backtest/nt_engine.py`, NautilusTrader 1.222.0 + QuantStats 0.0.86)
- **Motivation**: Evaluate whether replicating `DBMF` (iMGP DBi Managed Futures Strategy ETF, 0.85% ER, SG CTA Index 60-day Dynamic Beta replication) using a strictly lagged 60-day rolling Ridge regression on our 7 existing liquid TradFi ETFs can (H1) match or beat `DBMF` itself net of trading costs with zero ETF fee, and (H2) add Crisis Alpha / diversification to `LONG100_UNGATED` compared against our online live baseline `LIVE_EXACT` (`mom_ls_invvol_v1`) and our prior unlevered 60/40 hurdle `BLEND_60_40_LONG100_LC` (`K=53`).

---

## 1. Frozen Universe, Window, Costs & Baselines

- **Replication Target ETF**: `DBMF` (`data/factor_mining/cross_asset/DBMF.json`, Yahoo adjusted OHLCV, inception `2019-05-08`).
- **Factor Basis (7 existing TradFi ETFs, `data/factor_mining/cross_asset/`)**:
  - Equities: `SPY`, `EFA`
  - Rates / Bonds: `IEF`, `TLT`
  - Commodities / Real Assets: `GLD`, `DBC`
  - FX: `UUP`
- **Generalization Check Target (non-K diagnostic)**: `KMLM` (`data/factor_mining/cross_asset/KMLM.json`, inception `2020-12-02`, evaluated `2021-03-03 .. 2026-06-08`, `1,323` trading days).
- **US Equity Sleeve (`us_broad`)**: `541` low-survivorship S&P 500 stocks loaded via `bt1._build_panels_from_2011` (warmup from `2011-11-04`).
- **Primary Evaluation Window**:
  - **`2019-08-05 .. 2026-06-08`** (`1,720` NYSE trading days, `86` 20td rebalances, last rebalance `2026-05-11`).
  - `2019-08-05` is the first day with `60` strictly lagged `t-1` daily returns (`ret[d-60 .. d-1]`, covering price dates `2019-05-08 .. 2019-08-02`).
  - **`holdout 2026-06-18+` is strictly sealed** and excluded from all loaded series.
- **Sub-Periods**:
  - `2019-2021`: `2019-08-05 .. 2021-12-31`
  - `2022_only`: `2022-01-03 .. 2022-12-30` (inflation / rates shock, equity+bond bear market)
  - `2023-2026H1`: `2023-01-03 .. 2026-06-08`
- **Execution & Costs (`scripts/backtest/nt_engine.py`)**:
  - `next_open` fills (signal decided at `close[d]`, filled at `open[d+1]`).
  - `1×` baseline cost: `commission = 0.0005` (5 bps/fill), `slippage = 0.0003` (3 bps/fill), `cash_rate = 0.0`, `initial_capital = 100,000`.
  - `2×` cost stress (H1 arms): `commission = 0.0010`, `slippage = 0.0006`.
  - Note: `DBMF_BH` and `KMLM_BH` use Yahoo adjusted OHLCV, so the ETF expense ratio (`0.85%` ER for `DBMF`) and distributions are already baked into `DBMF_BH` returns; DIY replication pays zero ETF ER and pays only `nt_engine.py` trading costs.
- **Mandatory Live Baseline (`AGENTS.md`, 2026-12-19)**:
  - **`LIVE_EXACT`** = `因子量化-美股（实盘）` (`mom_ls_invvol_v1` `0.50/0.50`, `±20%` stops, `drawdown_scale=True`) on `us_broad` (`541`) over the exact same `2019-08-05 .. 2026-06-08` window.
- **Reference Benchmarks (non-K)**:
  - `LONG100_UNGATED` (`us_broad` 100% long-only momentum)
  - `TSMOM_BI_VOL15` (`K=50`, 9-asset, `2.0x` cap)
  - `TSMOM_LONG_CASH_VOL15` (`K=51`, 9-asset, `1.0x` cap)
  - `BLEND_60_40_LONG100_LC` (`K=53`, primary H2 hurdle: `60% LONG100_UNGATED + 40% TSMOM_LONG_CASH_VOL15`)
  - `DBMF_BH` (direct `DBMF` buy-and-hold)
  - `SPY_BH` (passive `SPY` buy-and-hold)

---

## 2. Exact Strategy Arms (Zero Parameter Sweeps)

On each rebalance date `d` (every `20` trading days starting `2019-08-05`):
- Take strictly lagged daily returns over the trailing `60` sessions ending at `d-1`: `y = ret_DBMF[d-60 .. d-1]`, `X = ret_7ETF[d-60 .. d-1]` (`T = 60`, `p = 7`). This explicitly simulates T+1 publication delay of hedge-fund / ETF daily returns.
- Standardize both target and predictors using sample mean and sample std (`ddof=1`, floor `std_floor = 1e-8`):
  - `z_y = (y - mean(y)) / max(std(y), 1e-8)`
  - `Z_X = (X - mean(X)) / max(std(X), 1e-8)`
- Solve closed-form Ridge regression with frozen penalty `alpha_ridge = 6.0` (`= 0.10 × 60`):
  - `b = (Z_X^T Z_X + alpha_ridge * I_7)^{-1} Z_X^T z_y`
- Map standardized coefficients back to raw portfolio return weights (`X @ w ≈ y`):
  - `w_i = b_i * (std(y) / max(std(X_i), 1e-8))`
- Clip per-ETF absolute weight: `w_i = clip(w_i, -0.50, +0.50)`.
- Scale proportionally if total gross exposure exceeds arm cap `G`: if `sum(|w_i|) > G`, multiply all `w_i` by `G / sum(|w_i|)`.

### Primary Trials (Counted Toward `fq_us K = 61, 62, 63, 64`)
1. **`DBMF_REPL_60D` (`K=61`, H1a)**: `G = 2.0`, `leverage = 2.0`, 7 TradFi ETFs, rebalanced every 20 trading days.
2. **`DBMF_REPL_60D_CAP1X` (`K=62`, H1b)**: `G = 1.0`, `leverage = 1.0` (unlevered parity vs `TSMOM_LONG_CASH_VOL15`).
3. **`BLEND_60_40_LONG100_DBMF_BH` (`K=63`, H2a)**: Daily-rebalanced `60% LONG100_UNGATED + 40% DBMF_BH`.
4. **`BLEND_60_40_LONG100_DBMF_REPL` (`K=64`, H2b)**: Daily-rebalanced `60% LONG100_UNGATED + 40% DBMF_REPL_60D`.

### Explicit Non-K Diagnostics
1. `BLEND_60_20_20`: Daily-rebalanced `60% LONG100_UNGATED + 20% TSMOM_LONG_CASH_VOL15 + 20% DBMF_BH`.
2. `KMLM_REPL_60D` vs `KMLM_BH` (`2021-03-03 .. 2026-06-08`): identical 60d Ridge formula (`G=2.0`) predicting `KMLM` instead of `DBMF`.
3. `DBMF_REPL_60D` `2×` cost stress (`commission=0.0010, slippage=0.0006`) and `DBMF_REPL_60D_CAP1X` `2×` cost stress.
4. Tracking diagnostics for `DBMF_REPL_60D`, `DBMF_REPL_60D_CAP1X`, and `KMLM_REPL_60D`: Pearson `corr`, `R²` (`1 - var(e)/var(y)`), annualized tracking error, OLS `beta` and annualized `alpha`, plus average weights (full window and `2022_only`).
5. **`20×` Column-wise Circular-Shift Placebos (`SEED = 20261224`)** on `DBMF_REPL_60D` rebalance target weights (preserves per-ETF marginal weight distribution and turnover scale, destroys regime timing; `placebo_p = (1 + #{sr_pl >= sr_obs}) / 21`).
6. Correlation matrix of daily returns between `LIVE_EXACT`, `LONG100_UNGATED`, `TSMOM_LONG_CASH_VOL15`, `DBMF_BH`, `DBMF_REPL_60D`, and `SPY_BH`.

---

## 3. Causality & Four-Risk Check

1. **Future Data**: Strict `t-1` lag (`ret[d-60 .. d-1]`) for both `y` and `X` at close `d`, filled at `open[d+1]`. No future returns, no full-sample standardization, no fitted hyperparameters.
2. **Survivorship Bias**: All 7 TradFi ETFs existed continuously over `2010–2026`; `DBMF` and `KMLM` are evaluated strictly from post-warmup inception (`2019-08-05` / `2021-03-03`). `us_broad` is low-survivorship S&P 500 (`541` names).
3. **Label Overlap**: Weekly clustered paired `z_week` (`~357` independent weeks over `2019-08..2026-06`).
4. **Multiple Testing**: Exactly 4 primary trials (`fq_us K = 61–64`), zero parameter search. Note that `DBMF` is a real ETF chosen because its managed-futures track record (`2022 +21.6%`) is publicly known; therefore `KMLM` generalization and `2023–2026H1` post-2022 performance are critical checks, and live promotion still requires forward S2 / sealed holdout S3.

---

## 4. Frozen Pass / Fail Decision Rules

### H1 Arms: `DBMF_REPL_60D` (`K=61`) & `DBMF_REPL_60D_CAP1X` (`K=62`)
- **`screen_pass`** if ALL of:
  1. `corr(r_cand, r_DBMF_BH) >= 0.50` (actually tracks managed-futures beta);
  2. `sharpe > LIVE_EXACT.sharpe` AND `total_return > LIVE_EXACT.total_return`;
  3. Weekly paired vs `LIVE_EXACT`: `mean_diff_bps > 0` AND `z_week >= 1.65`;
  4. `sharpe >= DBMF_BH.sharpe - 0.10` (competitive with buying the `0.85%` ER ETF directly);
  5. `2×` cost `total_return > 0.0` AND `placebo_p <= 0.10`;
  6. Positive return in at least `2` of `3` sub-periods (`2019-2021`, `2022_only`, `2023-2026H1`).
- **`partial`** if `corr >= 0.40`, `total_return > LIVE_EXACT.total_return`, and `sharpe > LIVE_EXACT.sharpe`, failing at least one strict gate (e.g., `z_week`, `DBMF_BH - 0.10`, `2×`, `placebo_p`, or sub-period count).
- **`fail`** otherwise.

### H2 Arms: `BLEND_60_40_LONG100_DBMF_BH` (`K=63`) & `BLEND_60_40_LONG100_DBMF_REPL` (`K=64`)
- **`screen_pass`** if ALL of:
  1. `sharpe > LIVE_EXACT.sharpe` AND `total_return > LIVE_EXACT.total_return` AND `calmar > LIVE_EXACT.calmar`;
  2. Weekly paired vs `LIVE_EXACT`: `mean_diff_bps > 0` AND `z_week >= 1.65`;
  3. **Tail-risk upgrade**: `abs(max_drawdown) <= abs(SPY_BH.max_drawdown) - 0.08` AND `calmar > LONG100_UNGATED.calmar`;
  4. **Incremental value vs existing K=53 hurdle**: `sharpe >= BLEND_60_40_LONG100_LC.sharpe` OR `abs(max_drawdown) < abs(BLEND_60_40_LONG100_LC.max_drawdown) - 0.01`;
  5. Positive return in `3/3` sub-periods (`2019-2021`, `2022_only`, `2023-2026H1`).
- **`partial`** if beats `LIVE_EXACT` (`z_week >= 1.65`) and cuts `MaxDD` vs `SPY_BH` by `>= 8pp`, missing one strict gate (such as trailing `BLEND_60_40_LONG100_LC`).
- **`fail`** otherwise.

**Safety Boundary**: Read-only S1 research. Live trading configs (`data/data.db`) are **never** modified by this study.
