# Pre-Registration: US `us_sue4` Multi-Year Rolling Walk-Forward Validation (2018–2026H1, `fq_us K=44`)

- **Date**: 2026-12-18
- **Track & Planned K**: `fq_us` (current `K = 43` -> planned `K = 44`, `K_increment = 1` primary hypothesis)
- **Stage**: S1 Multi-Year Rolling Walk-Forward Screening (`scripts/backtest/nt_engine.py`, NautilusTrader 1.222.0 + QuantStats 0.0.86)
- **Motivation**: In the single-year S1 screen (`2026-12-18-alphapilot-orthogonal-s1-report.md`, 49 rebalances), `AP-US1 (us_sue4)` improved every metric simultaneously on top of `ON/ID + risk4` (`val_neutral IC +0.0186 -> +0.0217`, MVO `+79.70% -> +92.89%`, Sharpe `2.220 -> 2.484`, MaxDD `-19.05% -> -14.37%`, InvVol `+54.00% -> +60.12%`, `placebo_p = 0.0476`), falling short of `screen_pass` solely on 1-year statistical power (`z_week = +1.01 < 1.65`). This preregistered 8-fold rolling Walk-Forward study expands the out-of-sample test span by ~8.5x (`2018-01-02 .. 2026-06-08`, ~424 weekly rebalances across hiking, COVID, 2022 bear, AI rally, and 2025–2026 regimes) while keeping `holdout` (`2026-06-18 .. 2026-12-16`) strictly sealed.

---

## 1. Frozen Data, Universe & Rolling Walk-Forward Protocol

- **Historical Price Panel (`2015-01-02 .. 2026-06-08`)**:
  - Calendar: `SPY` trading days from `2015-01-02` through `2026-06-08` (combining NAS MariaDB `nofx.us_daily` for `2015-01-02 .. 2020-12-16` with local `data/factor_mining/us/daily/SPY.json` for `2020-12-17 .. 2026-06-08`).
  - Training Universe (`us_broad` + tradable Binance bStocks, excluding `data_fetch.US_EXCLUDED`): `us_broad/daily` (`2011+`, 498 symbols) overlaid with `us/daily` (`2020-12+`) and backfilled `2015-01-02 .. 2020-12-16` from NAS MariaDB `nofx.us_daily` for any tradable bStocks missing pre-2020 history.
  - Strictly sealed holdout: **zero rows on or after `2026-06-18`** are used for training, feature scaling, evaluation, or backtesting.
- **Orthogonal Feature Sets**:
  - **Baseline (`base_180`)**: Alpha158 + Overnight/Intraday (`ON/ID`) + `risk4` US macro (`VIX_BETA60`, `VIX_SHOCK5`, `CREDIT_BETA60`, `DXY_BETA60`) = **180 features**.
  - **Candidate (`sue4_184`)**: Baseline + 4 strictly PIT AlphaPilot earnings surprise / PEAD features (`AP_EPS_SURP`, `AP_EPS_SURP_DECAY`, `AP_EPS_SURP_CHG`, `AP_EARN_FRESH` from `data/alphapilot/events/1d/us/` + `earnings/us.parquet`) = **184 features**.
- **Model**: Native Microsoft Qlib `DataHandlerLP` (`RobustZScoreNorm` fit strictly on fold `train`, `Fillna(0.0)`, `CSZScoreNorm`, `Fillna(0.0)`, `DropnaLabel`) + `cross_sectional_neutralize` + `LinearModel` (Ridge with inner-OOF alpha selection in `{50, 200, 1000, 5000}`, `horizon = 5`, `seed = 20261218`).
- **8 Non-Overlapping Rolling Walk-Forward Folds (3-Year Trailing Train + 5-Trading-Day Embargo)**:
  1. **Fold 1 (`2018`)**: Train `2015-01-02 .. 2017-12-22` -> Test `2018-01-02 .. 2018-12-31`
  2. **Fold 2 (`2019`)**: Train `2016-01-04 .. 2018-12-21` -> Test `2019-01-02 .. 2019-12-31`
  3. **Fold 3 (`2020`)**: Train `2017-01-03 .. 2019-12-23` -> Test `2020-01-02 .. 2020-12-31`
  4. **Fold 4 (`2021`)**: Train `2018-01-02 .. 2020-12-23` -> Test `2021-01-04 .. 2021-12-31`
  5. **Fold 5 (`2022`)**: Train `2019-01-02 .. 2021-12-23` -> Test `2022-01-03 .. 2022-12-30`
  6. **Fold 6 (`2023`)**: Train `2020-01-02 .. 2022-12-22` -> Test `2023-01-03 .. 2023-12-29`
  7. **Fold 7 (`2024`)**: Train `2021-01-04 .. 2023-12-21` -> Test `2024-01-02 .. 2024-12-31`
  8. **Fold 8 (`2025-2026H1`)**: Train `2022-01-03 .. 2024-12-23` -> Test `2025-01-02 .. 2026-06-08`
- **Portfolio & Execution (Stitched Full OOS `2018-01-02 .. 2026-06-08`)**:
  - Primary: Convex MVO (`convex_mvo.solve_rank_mvo`, `lambda_risk = 1.0`, `gamma_turn = 0.25`, `beta_limit = 0.05`, `min_weight_prune = 0.002`) on tradable US universe, `PortfolioRiskOverlay(long_stop_pct=0.0, short_stop_pct=0.20)`, `commission = 0.0005`, `slippage = 0.0003`, `next_open` fills via `scripts/backtest/nt_engine.py`, plus 20 matched random-score MVO placebo draws (`SEED = 20261218`).
  - Diagnostics (non-K): (a) InvVol portfolio across full `2018–2026H1`; (b) Year-by-year fold breakdown (`2018..2025-2026H1`); (c) Sub-period check (`2018–2021` vs `2022–2026H1` post-2022 regime).

---

## 2. Causality & Four-Risk Check

1. **Future data**: Each fold fits `RobustZScoreNorm` and Ridge strictly on `train` ending at least 5 trading days before the fold's test start; `events/1d/us` is PIT-stamped at `release_date + 1d UTC 00:00` and `earnings/us` shifted `+1` calendar day.
2. **Survivorship bias**: Known ~6.8% S&P 500 delisting gap documented in `2026-12-18-alphapilot-orthogonal-s1-report.md`; Baseline and Candidate use the exact same universe and masks on every date, so paired excess return cancels common universe drift.
3. **Label overlap**: Weekly clustered SE (`z_week`) on stitched 8.5-year paired equity difference (~440 independent weeks).
4. **Multiple testing**: Single primary hypothesis (`K_increment = 1`, `fq_us K = 44`), zero hyperparameter tuning or feature subset fishing.

---

## 3. Frozen Pass / Fail Decision Rule (`fq_us K=44`)

Comparing stitched 8.5-year OOS `sue4_184` against `base_180` on MVO:
- **`screen_pass`** if ALL of:
  1. Full-period mean `val_neutral RankIC` (broad) `> base` and `> 0`, AND `val_tradable RankIC > 0`;
  2. Full-period MVO `sharpe > base.sharpe` (and `max_drawdown` not worse by more than `3.0 pp` vs baseline);
  3. Paired weekly excess return `mean_diff_bps > 0` AND `z_week >= 1.65`;
  4. `placebo_p <= 0.10` (20 random-score MVO draws);
  5. Cross-regime consistency: `sue4_184` improves `val_neutral RankIC` in **at least 5 of 8 folds** AND has positive paired excess return in **at least 5 of 8 folds** (no single-year outlier dependence).
- **`partial`** if `paired.mean_diff_bps > 0` and (`mvo.sharpe > base.sharpe` or `broad_ic > base_broad_ic`), but fails `z_week >= 1.65` or fold consistency.
- **`fail`** otherwise.

**Default-Enable Policy**:
- **If `screen_pass`**: Enable `DEFAULT_AP_EVENTS['us'] = True`, `DEFAULT_AP_EVENTS_SUBSET = 'us_sue4'` in `scripts/factor_mining/qlib_kernel.py` (nightly offline Qlib scoring only; formal live trading configs in `data/data.db` remain **untouched**).
- **If `partial` or `fail`**: Keep `DEFAULT_AP_EVENTS['us'] = False`.
