# Pre-Registration: AlphaPilot Orthogonal Datasets S1 Validation (US Events & Crypto OI/Spot)

- **Date**: 2026-12-18
- **Tracks & Planned K**:
  - `fq_us`: current `K = 41` -> planned `K = 42, 43` (`K_increment = 2`)
  - `fq_crypto`: current `K = 46` -> planned `K = 47, 48` (`K_increment = 2`)
- **Stage**: S1 Offline Screening (`scripts/backtest/nt_engine.py`, NautilusTrader 1.222.0 + QuantStats 0.0.86)
- **Data Source**: Free Parquet datasets downloaded locally via authorized AlphaPilot MCP `data_urls` (0 sandbox compute credits spent):
  - US: `data/alphapilot/events/1d/us/{2015..2026}.parquet` (1,662,332 rows, 498/498 `us_broad` coverage), `data/alphapilot/earnings/us.parquet` (235,531 rows, 496/498 `us_broad` coverage), `data/alphapilot/index_members/us.parquet` (diagnostic survivorship check).
  - Crypto: `/Volumes/homes/liz/nofx_data/datasets/alphapilot/oi/1h/crypto/{2020-08..2026-12}.parquet` (77 monthly files, 99/100 local crypto symbols) and `spot/1h/crypto/{2022-01..2026-12}.parquet` (60 monthly files, 81/100 local crypto symbols), aggregated strictly by UTC day into `data/factor_mining/crypto/alt_daily/` daily caches.

---

## 1. Frozen Baselines & Evaluation Protocols

### A. US Equities (`fq_us`)
- **Baseline Model**: Current production Qlib US baseline in `scripts/factor_mining/qlib_kernel.py` — `LinearModel`, `horizon = 5`, `us_broad` (498 S&P 500 + tradable Binance bStocks) transfer training, `include_overnight_intraday = True`, `include_macro = True`, `macro_subset = 'risk4'` (180 features), `include_fundamentals = False`, `seed = 20261218`.
- **Portfolio & Execution**: Identical to `scripts/backtest/us_macro_subset_ablation_s1_study.py` — Convex MVO (`convex_mvo.solve_rank_mvo`, `lambda_risk = 1.0`, `gamma_turn = 0.25`, `beta_limit = 0.05`, `min_weight_prune = 0.002`), `PortfolioRiskOverlay(long_stop_pct=0.0, short_stop_pct=0.20, vol_adaptive_stop=False, rolling_exit=False, drawdown_scale=False)`, `commission = 0.0005`, `slippage = 0.0003`, `next_open` fills. InvVol reported alongside as diagnostic only.
- **Splits**: Standard `panel.make_splits(us_panels, h=5, windows)` — `holdout` strictly sealed and untouched.

### B. Crypto Perpetuals (`fq_crypto`)
- **Baseline Model**: Current production Qlib Crypto baseline — `LinearModel`, `horizon = 3`, 100-symbol top-N universe, Alpha158 + `funding` + `premium` (164 features), `include_carry_plus = False`, `include_microstructure = False`, `seed = 20261218`.
- **Portfolio & Execution**: Identical to `p0._market_setup(root, "crypto")` — protected InvVol (`p0._build_crypto_protected_invvol`), `PortfolioRiskOverlay(long_stop_pct=0.20, short_stop_pct=0.20)`, `commission = 0.0005`, `slippage = 0.0003`, historical funding carry applied (`ltw._build_crypto_carry`).
- **Splits**: Standard `panel.make_splits(crypto_panels, h=3, windows)` — `holdout` strictly sealed and untouched.

---

## 2. Causality & Four-Risk Audit

1. **Future Data (Strict PIT Verification)**:
   - Verified directly on `AAPL` (`2026-11-02` earnings release in `earnings/us.parquet` first appears on `2026-11-03 00:00:00 UTC` in `events/1d/us`): AlphaPilot stamps `events/1d/us` on `release_date + 1d UTC 00:00`. All forward-fills (`ffill`) are strictly backward-looking; `days_since_earnings` counts calendar/trading days since the last observed PIT `eps_surprise` change or `earnings/us` row with `date + 1d <= t`.
   - For `oi/1h/crypto` and `spot/1h/crypto`, hourly rows with `datetime` inside UTC calendar day `t` (`00:00..23:00 UTC`) are aggregated to UTC day `t` (snapshot fields take last bar of day `t`; volume fields sum over day `t`), matching the exact `23:59:59 UTC` close of daily OHLCV bars. Zero forward shifts.
2. **Survivorship Bias**: Identical universes and masks between Baseline and Candidate within each track. In addition, a non-K diagnostic using `index_members/us.parquet` will quantify what share of `us_broad` validation names were active S&P 500 constituents during `val`.
3. **Label Overlap**: Weekly clustered paired excess return `z_week` (`qlib_s1_study._weekly_paired_stats`) accounts for multi-day holding autocorrelation (`h=5` US, `h=3` crypto).
4. **Multiple Testing**: Exactly 4 pre-registered trials (`2` on `fq_us`, `2` on `fq_crypto`) + 20 random-score placebo draws per market (`SEED = 20261218`), all logged to `data/evolution/ledger.jsonl`.

---

## 3. Exact Feature Definitions

### Track 1: US Events (`events/1d/us` + `earnings/us`)

#### Pillar A: Earnings Surprise & PEAD Drift (`us_sue4`, 4 features)
Let `surp = eps_surprise.clip(-1.0, 1.0)` (PIT state from `events/1d/us`, forward-filled up to 120 trading days after last update) and `age_d` = trading days elapsed since the latest PIT earnings date (`date + 1d <= t` in `earnings/us` with finite `eps`, fallback to `surp` change date).
1. `AP_EPS_SURP`: `surp` (latest clipped EPS surprise)
2. `AP_EPS_SURP_DECAY`: `surp * exp(-age_d / 45.0)` (PEAD exponential drift decay)
3. `AP_EPS_SURP_CHG`: `surp - surp.shift(63)` (quarter-over-quarter surprise acceleration)
4. `AP_EARN_FRESH`: `sign(surp) * exp(-age_d / 20.0)` (fresh post-earnings beat/miss impulse)

#### Pillar B: Insider Open-Market Flow & Cash Yield (`us_events7` = `us_sue4` + 3 features)
Let `ib = insider_buy_90d.clip(lower=0.0)`, `isell = insider_sell_90d.clip(lower=0.0)`, `div = dividend_ttm.clip(lower=0.0)`, `c = close`.
5. `AP_INSIDER_NET90`: `(ib - isell) / (ib + isell + 1.0)` (bounded `[-1, +1]` insider net buy ratio; `0` when both zero)
6. `AP_INSIDER_BUY_LOG90`: `log1p(ib)` (open-market insider buying dollar intensity)
7. `AP_DIV_YIELD`: `(div / (c + 1e-12)).clip(0.0, 0.25)` (trailing 12m dividend yield)

### Track 2: Crypto Positioning & Spot-Perp Flow (`oi/1h/crypto` + `spot/1h/crypto`)

#### Pillar A: Open Interest & Smart-Money Positioning (`crypto_oi7`, 7 features)
Let `oi = open_interest.where(open_interest > 0)`, `tpr = top_position_ratio.where(top_position_ratio > 0)`, `ar = account_ratio.where(account_ratio > 0)`, `ret5 = close / close.shift(5) - 1.0`.
1. `AP_OI_CHG1`: `log(oi / oi.shift(1)).clip(-1.0, 1.0)`
2. `AP_OI_CHG5`: `log(oi / oi.shift(5)).clip(-2.0, 2.0)`
3. `AP_OI_CHG20`: `log(oi / oi.shift(20)).clip(-3.0, 3.0)`
4. `AP_OI_PRICE_INTER5`: `AP_OI_CHG5 * ret5`
5. `AP_TOP_POS_Z20`: 20d rolling z-score of `log(tpr)` clipped to `[-3, 3]`
6. `AP_SMART_DIV`: `(log(tpr) - log(ar)).clip(-3.0, 3.0)` (whale position ratio minus retail account ratio)
7. `AP_SMART_DIV_CHG5`: `AP_SMART_DIV - AP_SMART_DIV.shift(5)`

#### Pillar B: Spot-vs-Perp Basis & Flow (`crypto_oi_spot11` = `crypto_oi7` + 4 features)
Let `sc = spot_close.where(spot_close > 0)`, `sv = spot_volume.clip(lower=0.0)`, `stbv = spot_taker_buy_volume.clip(lower=0.0)`, `perp_usd = volume * vwap`, `spot_usd = sv * sc`.
8. `AP_SPOT_PERP_BASIS`: `log(close / sc).clip(-0.10, 0.10)`
9. `AP_SPOT_PERP_BASIS_Z20`: 20d rolling z-score of `AP_SPOT_PERP_BASIS` clipped to `[-3, 3]`
10. `AP_SPOT_VOL_SHARE5`: `spot_usd.rolling(5, min_periods=3).sum() / (spot_usd.rolling(5, min_periods=3).sum() + perp_usd.rolling(5, min_periods=3).sum() + 1e-12)`
11. `AP_SPOT_TBR5`: `(2.0 * (stbv / (sv + 1e-12)).clip(0.0, 1.0) - 1.0).rolling(5, min_periods=3).mean()`

---

## 4. Pre-Registered Hypotheses & Decision Rules

| ID | Track & K | Subset | Description |
|---|---|---|---|
| **AP-US1** | `fq_us K=42` | `us_sue4` | +4 US earnings surprise / PEAD features on top of `ON/ID + risk4` (180 -> 184f) |
| **AP-US2** | `fq_us K=43` | `us_events7` | +7 US events features (SUE + Insider + Dividend) on top of `ON/ID + risk4` (180 -> 187f) |
| **AP-CR1** | `fq_crypto K=47` | `crypto_oi7` | +7 Crypto OI & whale-vs-retail positioning features on top of baseline (164 -> 171f) |
| **AP-CR2** | `fq_crypto K=48` | `crypto_oi_spot11` | +11 Crypto OI + Spot-vs-Perp basis & flow features on top of baseline (164 -> 175f) |

### Frozen Pass/Fail Criteria
- **US (`fq_us`)**: Identical to `us_macro_subset_ablation_s1_study.py` (`_classify_h1`):
  - **`screen_pass`** requires ALL of: `cand.val_neutral.rank_ic > base.val_neutral.rank_ic` and `> 0`, `cand.val_tradable.rank_ic > 0`, `cand.mvo.sharpe > base.mvo.sharpe`, `abs(cand.mvo.max_drawdown) <= 0.25`, `paired.mean_diff_bps > 0`, `paired.z_week >= 1.65`, `placebo_p <= 0.10`.
  - **`partial`** if `paired.mean_diff_bps > 0` and (`ic_ok` or `sr_ok`).
  - **`fail`** otherwise.
- **Crypto (`fq_crypto`)**: Identical to `p1_orthogonal_features_s1_study.py` (`_classify_p1`):
  - **`screen_pass`** requires ALL of: `cand.val_neutral.rank_ic > base.val_neutral.rank_ic` and `> 0`, `cand.nt.sharpe > base.nt.sharpe`, (`abs(cand.nt.max_drawdown) <= 0.25` or `<= abs(base.nt.max_drawdown)`), `paired.mean_diff_bps > 0`, `paired.z_week >= 1.65`, `placebo_p <= 0.10`.
  - **`partial`** if `paired.mean_diff_bps > 0` and (`ic_beats` or `sr_beats`).
  - **`fail`** otherwise.

**Default-Enable Policy**: Only trials achieving `screen_pass` will be considered for default enablement in `scripts/factor_mining/qlib_kernel.py`. Live trading configs (`data/data.db`) are **never** modified.
