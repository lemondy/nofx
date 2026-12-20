# Pre-Registration: Crypto Order-Flow & Trade-Intensity Microstructure Features (S1)

- **Date**: 2026-12-17
- **Track**: `fq_crypto` (current `K = 42` -> planned `K = 43, 44, 45`, `K_increment = 3`)
- **Stage**: S1 Offline Screening (NautilusTrader + QuantStats via `scripts/backtest/nt_engine.py`)
- **Motivation**: Local NAS MariaDB `nofx.crypto_klines` (`market='binance_um'`, `interval='1d'`) already stores `taker_buy_volume`, `taker_buy_quote_volume`, and `count` (trade count) for **100/100** local crypto symbols from `2020-01-01` through `2026-11-18` (99.67% non-zero coverage, covering 100% of `train` and `val`), yet `scripts/factor_mining/qlib_kernel.py` currently only consumes OHLCV + `funding` + `premium`. Inspired by the AlphaPilot data catalog audit (`kline/1d/crypto` `taker_buy_volume` & `trade_count`), we test whether these already-available order-flow and trade-intensity microstructure features provide positive out-of-sample incremental alpha over the frozen `fq_crypto` baseline.

---

## 1. Frozen Baseline & Data Splits

- **Market**: `crypto` (`data/factor_mining/crypto/daily/*.json`, 100 symbols, top-N universe mask per `scripts/factor_mining/config.py`).
- **Baseline Model**: `LinearModel` in `scripts/factor_mining/qlib_kernel.py` (`horizon = 3`, `DEFAULT_CARRY_PLUS['crypto'] = False`, Alpha158 + `FUND1/7/30/FUND_CHG` + `PREM1/7`, `seed = 20261217`).
- **Portfolio Construction & Execution**: Identical to `p0._market_setup(root, "crypto")` (`qlib-crypto-linear-h3-stateless-invvol-protected`), `p0._build_crypto_protected_invvol` (3-day rebalance, inverse-vol weighting), `PortfolioRiskOverlay(long_stop_pct=0.20, short_stop_pct=0.20, vol_adaptive_stop=False, rolling_exit=False, drawdown_scale=False)`, `commission = 0.0005` (5 bps), `slippage = 0.0003` (3 bps), funding carry applied (`ltw._build_crypto_carry`).
- **Time Splits (from `panel.make_splits`, `h = 3`, `windows = {'train': 1095, 'val': 365, 'holdout': 180}`)**:
  - `train`: `2022-06-20` to `2025-06-13` (1,090 days)
  - `val` (OOS screening window): `2025-06-19` to `2026-06-13` (360 days)
  - `holdout`: `2026-06-19` to `2026-12-15` (180 days) — **strictly sealed and untouched**.
- **Data Version**: Local `data/factor_mining/crypto/daily/` (updated `2026-12-17`) + NAS MariaDB `nofx.crypto_klines` (`binance_um`, `1d`, `2020-01-01` to `2026-11-18`) exported to `data/factor_mining/crypto/alt_daily/{taker_buy_volume,taker_buy_quote_volume,trade_count}/<SYMBOL>.json`.

---

## 2. Causality & Risk Audit (Zero-Lookahead Check)

1. **Future data**: `taker_buy_volume`, `taker_buy_quote_volume`, and `trade_count` on UTC day `t` are finalized at `23:59:59.999 UTC` of day `t`, identical to `close` and `volume`. All rolling transforms use trailing windows (`rolling(w)`) only; zero forward shifts.
2. **Survivorship bias**: Identical 100-symbol universe and `panels.mask` as baseline; paired daily/weekly equity diff isolates feature delta under the exact same universe.
3. **Label overlap**: 3-day horizon (`h = 3`) matches baseline; weekly non-overlapping paired excess-return `z_week` (`qlib_s1_study._weekly_paired_stats`) accounts for autocorrelation.
4. **Multiple testing**: Exactly 3 pre-registered trials (`H1`, `H2`, `H3`) logged to `data/evolution/ledger.jsonl` (`K = 43, 44, 45`), plus 20 random-score placebo draws (`SEED = 20261217`) under the identical portfolio/execution stack.

---

## 3. Exact Feature Definitions (12 Features, 2 Pillars)

Let `eps = 1e-12`, `v = volume`, `qv = volume * vwap`, `tbv = taker_buy_volume`, `tbqv = taker_buy_quote_volume`, `cnt = trade_count`, `ret1 = close / close.shift(1) - 1`.
Let `tbr = (tbv / (v + eps)).clip(0.0, 1.0)` (masked where `v <= 0` or `tbv` is NaN), and `ofi = 2.0 * tbr - 1.0`.
Let `log_cnt = log(cnt.where(cnt > 0) + 1.0)`, `avg_trade_usd = qv / (cnt.where(cnt > 0) + eps)`, `log_ats = log(avg_trade_usd.where(avg_trade_usd > 0) + 1.0)`.

### Pillar A: Order-Flow Imbalance (`ofi7`, 7 features)
1. `TBR1`: `ofi`
2. `TBR5`: `ofi.rolling(5, min_periods=3).mean()`
3. `TBR20`: `ofi.rolling(20, min_periods=10).mean()`
4. `TBR_REV5`: `ofi - TBR5`
5. `TBR_Z20`: `(ofi - TBR20) / (ofi.rolling(20, min_periods=10).std(ddof=1) + 1e-6)`
6. `OF_RET_CORR20`: `ofi.rolling(20, min_periods=10).corr(ret1)`
7. `NET_BUY_VOL_RATIO5`: `(2.0 * tbqv - qv).rolling(5, min_periods=3).sum() / (qv.rolling(5, min_periods=3).sum() + eps)` (clipped to `[-1, 1]`)

### Pillar B: Trade Intensity & Average Trade Size (`activity5`, 5 features)
8. `CNT_CHG5`: `log_cnt - log_cnt.rolling(5, min_periods=3).mean()`
9. `CNT_CHG20`: `log_cnt - log_cnt.rolling(20, min_periods=10).mean()`
10. `ATS_CHG5`: `log_ats - log_ats.rolling(5, min_periods=3).mean()`
11. `ATS_CHG20`: `log_ats - log_ats.rolling(20, min_periods=10).mean()`
12. `ATS_TBR_INTER5`: `ATS_CHG5 * TBR5`

---

## 4. Pre-Registered Hypotheses & Pass/Fail Rules

| ID | Track & K | Feature Subset | Description |
|---|---|---|---|
| **H1** | `fq_crypto K=43` | `micro12` (`ofi7` + `activity5`) | Full 12-feature crypto order-flow & trade-intensity set |
| **H2** | `fq_crypto K=44` | `ofi7` | Order-flow imbalance pillar only (7 features) |
| **H3** | `fq_crypto K=45` | `activity5` | Trade intensity & average trade size pillar only (5 features) |

### Decision Rule (Frozen, Identical to P1 `fq_crypto` Screening)
For each trial `Hi` compared against the identical-seed Baseline:
- **`fail`** if:
  - `val_neutral.rank_ic <= 0`, OR
  - paired weekly excess return `mean_diff_bps <= 0`, OR
  - neither `val_neutral.rank_ic` nor `nt.sharpe` improves over baseline.
- **`screen_pass`** if ALL of:
  1. `cand.val_neutral.rank_ic > base.val_neutral.rank_ic` and `> 0`;
  2. `cand.nt.sharpe > base.nt.sharpe`;
  3. `abs(cand.nt.max_drawdown) <= 0.25` OR `abs(cand.nt.max_drawdown) <= abs(base.nt.max_drawdown)`;
  4. `paired.mean_diff_bps > 0` AND `paired.z_week >= 1.65`;
  5. `placebo_p <= 0.10` (20 random-score draws).
- **`partial`** otherwise when `paired.mean_diff_bps > 0` and at least one of `ic_beats` or `sr_beats` holds.

**Default-Enable Policy**: Only if at least one hypothesis achieves `screen_pass` will the winning subset be enabled in `DEFAULT_CRYPTO_MICROSTRUCTURE` in `scripts/factor_mining/qlib_kernel.py`. Live trading configs (`data/data.db`) are **never** modified by this S1 study.
