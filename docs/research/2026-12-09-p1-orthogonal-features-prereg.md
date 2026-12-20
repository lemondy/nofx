# Pre-Registration: P1 Orthogonal Non-OHLCV & Microstructure Feature Upgrades S1 Study (2026-12-09)

> Frozen BEFORE computing any RankIC, backtest return, Sharpe, MaxDD, turnover, or placebo statistic for P1-H1..H4. Parameters and verdict rules below are immutable once hashed (`PREREG_SHA256`).

## 1. Motivation & Non-Duplication Audit

P0 (`2026-12-09-p0-qlib-rank-mvo-report.md`) established that non-linear `LambdaRank` tree splits fail to transfer better than Ridge `LinearModel` across all three markets, while US Convex MVO reduced turnover by 87% (`0.776 -> 0.102`, `+25.53%` / `SR 0.992`, `partial`). Meanwhile, all active Qlib pipelines still feed `LinearModel` predominantly raw `Alpha158` close-to-close OHLCV features:

1. **Overnight vs Intraday Return Mixing (`P1-H1` US, `P1-H2` HK)**: Close-to-close returns blend overnight institutional/macro gaps (`Open[t] / Close[t-1]`) with intraday liquidity/reversion flow (`Close[t] / Open[t]`). Per Lou, Polk & Skouras (2019), these legs have opposing autocorrelation structures; separating them gives `LinearModel` orthogonal predictors with zero extra data.
2. **Missing Cross-Market Lead-Lag for HK (`P1-H3` HK)**: HKEX equities (`244` universe / `13` Binance perpetuals) had negative `val_tradable RankIC (-0.09301)` using domestic OHLCV alone. China ADRs (`BABA`, `PDD`) and US Tech bellwethers (`NVDA`, `TSM`, `SPY`) close at `~04:00–05:00 HKT` — strictly before HKEX opens (`09:30 HKT`) and closes (`16:00 HKT`) — transmitting overnight repricing proportionally to each HK stock's causal sensitivity (`beta_adr`, `beta_tech`).
3. **Under-Exploited Crypto Carry/Basis Dynamics (`P1-H4` Crypto)**: Existing `qlib_kernel` uses only 6 raw funding/premium snapshots (`FUND1/7/30`, `FUND_CHG`, `PREM1/7`), omitting cumulative multi-horizon carry, time-series z-scored funding/basis surprises, basis reversion (`PREM1 - PREM7`), and carry-momentum / funding-volume crowding interactions.

Explicitly **excluded** (never repeated): `LGBModel(mse)`, `DEnsembleModel`, `LambdaRank`, static SEC fundamentals (`0/18`), Blitz residual momentum, negative funding filter (`fq_crypto K=8`), and size-tier splits.

---

## 2. Frozen Hypotheses, Tracks & Exact Feature Specifications

Total primary trials pre-registered: **4** (`fq_us K=28`, `fq_hk K=8, 9`, `fq_crypto K=31`), all `change_type="A"`, disclosed in full to `data/evolution/ledger.jsonl`.

### P1-H1 (`fq_us K=28`) & P1-H2 (`fq_hk K=8`) — Overnight vs Intraday Decomposition
- **Idea IDs**: `qlib-us-overnight-intraday-v1` (`us h=5 broad_to_tradable`), `qlib-hk-overnight-intraday-v1` (`hk h=20`)
- **Causal Features Added (`18` features on top of `Alpha158`)**:
  - `ON1 = log(open[t] / close[t-1])` (clipped only via standard `RobustZScoreNorm` inside Qlib), `ID1 = log(close[t] / open[t])`.
  - For each window `w in (5, 10, 20, 60)`:
    - `ON_SUM{w}` = `rolling(w).sum()` of `ON1`
    - `ID_SUM{w}` = `rolling(w).sum()` of `ID1`
    - `ONI_SPREAD{w}` = `ON_SUM{w} - ID_SUM{w}`
    - `ON_VOL_SHARE{w}` = `std(ON1, w) / (std(ON1, w) + std(ID1, w) + 1e-12)`
- **Control**: Exact same `LinearModel(ridge)` pipeline, splits, style neutralizers (`beta_60, size_proxy, vol_30, liq_30`), and downstream `invvol` + stop overlay (`us`: `0%/20%`; `hk`: `None`).

### P1-H3 (`fq_hk K=9`) — HK Cross-Market US-ADR & US-Tech Overnight Lead-Lag
- **Idea ID**: `qlib-hk-adr-leadlag-v1` (`hk h=20`, `Alpha158` + `8` cross-market features)
- **Strict Causality Alignment**: On HK bar date `d`, only US closes from `us_date < d` (most recent closed US session prior to calendar date `d`) are mapped onto `d` via forward fill strictly from prior US dates (`merge_asof(..., direction='backward', allow_exact_matches=False)`).
- **US Baskets (local `data/factor_mining/us/daily/`)**:
  - `ADR` basket = equal-weight daily log return of `BABA`, `PDD`.
  - `TECH` basket = equal-weight daily log return of `NVDA`, `TSM`.
  - `HK_BM` = `2800.HK` daily log return (from `panels.benchmark_close`).
- **Causal Features Added (`8` features)**:
  - Rolling 60-day (`min_periods=30`) betas `beta_adr = cov(ret_hk, r_adr_lag) / var(r_adr_lag)` and `beta_tech = cov(ret_hk, r_tech_lag) / var(r_tech_lag)`, clipped to `[-2.0, 2.0]`, and `corr_adr = corr_60d(ret_hk, r_adr_lag)`.
  - `ADR_BETA60 = beta_adr`, `TECH_BETA60 = beta_tech`, `ADR_CORR60 = corr_adr`
  - `ADR_LEAD1 = beta_adr * r_adr_lag`, `ADR_LEAD5 = beta_adr * rolling_sum(r_adr_lag, 5)`
  - `TECH_LEAD1 = beta_tech * r_tech_lag`, `TECH_LEAD5 = beta_tech * rolling_sum(r_tech_lag, 5)`
  - `ADR_REL_HK5 = beta_adr * (rolling_sum(r_adr_lag, 5) - rolling_sum(r_hk_bm, 5))`

### P1-H4 (`fq_crypto K=31`) — Crypto Carry, Basis Reversion & Crowding Interactions
- **Idea ID**: `qlib-crypto-carry-basis-v1` (`crypto h=3`, `Alpha158` + `6` existing alt + `10` new interaction/z features)
- **Causal Features Added (`10` features from existing `funding` / `premium` / `close` / `volume`)**:
  - `FUND_SUM3`, `FUND_SUM14`, `FUND_SUM30` (rolling sum of `FUND1`)
  - `FUND_Z30 = (FUND1 - mean30(FUND1)) / (std30(FUND1) + 1e-6)`
  - `PREM_MA3 = rolling_mean(PREM1, 3)`, `PREM_REV3 = PREM1 - PREM7`
  - `PREM_Z30 = (PREM1 - mean30(PREM1)) / (std30(PREM1) + 1e-6)`
  - `CARRY_MOM10 = FUND7 * ROC10`
  - `BASIS_VOL20 = PREM7 / (STD20 + 1e-6)`
  - `FUND_CROWD10 = FUND7 * VMA10`

---

## 3. Data Splits, Engine, Placebos & Verdict Rules

- **Splits**: Strictly `panel.make_splits` `val` window (`holdout` strictly **SEALED**).
- **Engine & Costs**: Exclusively `scripts/backtest/nt_engine.py` (`NautilusTrader 1.222.0 + QuantStats 0.0.86`, `execution="next_open"`, `5 bps` commission + `3 bps` slippage + crypto funding carry).
- **Random Control**: `N = 20` matched cross-sectional random score placebos per market (`SEED = 20261209`).
- **Pre-Registered Verdict Rules (evaluated on `VAL` vs exact `LinearModel Alpha158` baseline)**:
  1. **`screen_pass`**:
     - `val_neutral RankIC > baseline val_neutral RankIC` AND `val_neutral RankIC > 0` (for `us`, `val_tradable RankIC > 0` as well);
     - NautilusTrader `paired daily excess Δ(candidate - baseline) > 0` with `z_week >= 1.65`;
     - `net_sharpe(candidate) > net_sharpe(baseline)` and `abs(max_drawdown(candidate)) <= 0.25` (or improves vs baseline);
     - `placebo_p <= 0.10`.
  2. **`partial`**:
     - (`val_neutral RankIC > baseline` AND `Δ > 0`) OR (`Δ > 0` AND `net_sharpe(candidate) > net_sharpe(baseline)`), but fails `z_week >= 1.65` or `placebo_p <= 0.10`.
  3. **`fail`**:
     - Otherwise (`Δ <= 0` or `net_sharpe <= baseline` or `val_neutral RankIC <= 0`).

All 4 trials (including failures) will be recorded in `docs/research/2026-12-09-p1-orthogonal-features-report.md`, `data/evolution/ledger.jsonl`, `web/src/constants/researchLog.ts`, and `docs/research/quant-research-log.html`. Formal live trading configs remain untouched.
