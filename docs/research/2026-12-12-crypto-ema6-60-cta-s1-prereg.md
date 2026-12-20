# Pre-Registration: Standalone Bi-Directional `EMA6/EMA60` CTA S1 Study (2026-12-12)

> Frozen BEFORE executing any `PRE_VAL` (`2021-01-01..2025-05-24`) backtest, `2026-12-09` tail update, or standalone `EMA6/60` placebo draw. Parameters and verdict criteria below are immutable once hashed (`PREREG_SHA256`).

## 1. Motivation & Non-Duplication Audit

Prior `fq_crypto` studies (`2026-12-12-crypto-multi-engine-weekend-report.md`) observed that bi-directional `EMA6/EMA60` CTA (`D2` diagnostic on 10 majors) returned `+16.52% (SR 0.562)` on `VAL` and `+41.13% (SR 1.911)` on `HOLDOUT`, nearly uncorrelated (`r = 0.0977`) with the cross-sectional baseline `B_cs_ls`, and beat `20/20` placebos when blended (`placebo_p = 0.0476`). Earlier `fq_crypto K=19` only tested **long-only/cash** 30d TSMOM (`-8.37%` in bear market).

**Remaining Blind Gap Before Any Paper Observation (S2)**:
We have **never** evaluated bi-directional `EMA6/EMA60` CTA on:
1. Multi-year **`PRE_VAL` (`2021-01-01 .. 2025-05-24`, 4.4 years / ~1,605 days)** covering the 2021 bull cycle, 2022 crypto winter, 2023 sideways range, and 2024 ETF bull;
2. Year-by-year robustness (`2021..2026`) net of `5bp+3bp` execution costs and historical 8h funding carry;
3. **Standalone** circular-shift placebos on `PRE_VAL` (`N = 20`) and `VAL` (`N = 20`).

---

## 2. Frozen Specifications (`fq_crypto`, Change Type `E`)

Total primary trials pre-registered: **2**, appended sequentially to `data/evolution/ledger.jsonl`.

### Universe, Engine & Splits
- **10 Liquid Majors** (all contiguous from `<= 2020-09-23` to `2026-12-10`):
  `["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT", "ADAUSDT", "AVAXUSDT", "LINKUSDT", "LTCUSDT"]`
- **Engine & Costs**: `scripts/backtest/nt_engine.py` (`NautilusTrader 1.222.0` + `QuantStats 0.0.86`, `1d`, `execution="next_open"`, `commission=0.0005`, `slippage=0.0003`, historical 8h `CarryConfig`, `PortfolioRiskOverlay(long_stop_pct=0.20, short_stop_pct=0.20)`).
- **Splits**:
  - **`PRE_VAL` (`2021-01-01 .. 2025-05-24`, 4.4y)**: True blind historical out-of-discovery check;
  - **`VAL` (`2025-05-30 .. 2026-05-24`, 1y)**: Primary `fq_crypto` validation window;
  - **`HOLDOUT` (`2026-05-30 .. 2026-12-09`, ~6.3m)**: Confirmation window.
- **Comparators**:
  - Active `B_cs_ls` (`crypto/ensemble.json` + `zoo.json` `h=3`, `ls_invvol_protected_v1`);
  - Equal-Weight 10-Majors Buy & Hold (`EW10_BH`).

### H1 (`fq-crypto-ema6-60-cta-v1`, Priority 1) — Canonical `1.0x` Bi-Directional `EMA6/EMA60` CTA
- Compute causally on daily closes `<= d`: `EMA6 = EWM(span=6, adjust=False)`, `EMA60 = EWM(span=60, adjust=False)`, `vol30 = pct_change().rolling(30, min_periods=20).std(ddof=1)`.
- Signal: `sig_i = +1` if `EMA6 > EMA60`, `-1` if `EMA6 < EMA60`, else `0`.
- Allocation: `w_i = sig_i * inv_vol_weight(vol30, total_gross=1.0, max_name_cap=0.20)`.
- Rebalance trigger: emit weights whenever any coin's `sig_i` changes sign OR every 7 calendar days (`day_idx % 7 == 0`).

### H2 (`fq-crypto-ema6-60-vol20-v1`, Priority 2) — Causal `20%` Vol-Targeted `EMA6/EMA60` CTA
- Exact same signals and base `inv_vol` ratios as `H1`, scaled on rebalance days by a causal portfolio-volatility multiplier:
  - Compute realized trailing 20-day daily return series `r_proxy` using day `t-1` unscaled CTA target weights applied to day `t` returns (strictly `<= d`), `port_vol20 = std(r_proxy[-20:], ddof=1) * sqrt(365)`.
  - `scale = clip(0.20 / max(port_vol20, 1e-6), 0.25, 1.0)` (if `< 15` valid prior days, `scale = 1.0`).
  - Final target: `w_i(vol20) = round(scale * w_i(H1), 6)`.

---

## 3. Standalone Placebos (`N = 20`) & Verdict Rules

- **Circular-Shift Placebos (`N = 20`, `SEED = 20261212`) on BOTH `PRE_VAL` and `VAL`**:
  Per-coin sign streams circularly shifted by random offsets `>= 30` days (preserving trend persistence and stop-loss dynamics), fed natively into `nt_engine`.
- **Pre-Registered Verdict Rules**:
  1. **`screen_pass`** (justifies creating an **S2 Paper Observation** trader):
     - **Multi-year standalone consistency**: Net return > 0 AND `net_sharpe >= 0.50` on **ALL THREE** splits (`PRE_VAL`, `VAL`, `HOLDOUT`), with `abs(max_drawdown) <= 0.35` on `VAL` and `HOLDOUT` (`<= 0.25` preferred);
     - **Standalone placebo specificity**: `placebo_p(PRE_VAL) <= 0.10` AND `placebo_p(VAL) <= 0.10` (beats `>= 18/20` time-shifted sign streams);
     - **Baseline comparison**: Net Sharpe strictly beats `B_cs_ls` on both `PRE_VAL` and `VAL`, AND `50/50` blend `(0.50 * B_cs_ls + 0.50 * CTA)` improves Sharpe over `B_cs_ls` on both `PRE_VAL` and `VAL`.
  2. **`partial`**:
     - Positive return and Sharpe `>= 0.50` on 2 of 3 splits OR beats `B_cs_ls` on `VAL`/`HOLDOUT`, while missing `PRE_VAL` `placebo_p <= 0.10`, `PRE_VAL` Sharpe `>= 0.50`, or MaxDD hurdle.
  3. **`fail`**:
     - Negative net return or `Sharpe < 0.20` on `PRE_VAL`, OR fails `PRE_VAL` placebo (`placebo_p > 0.25`), OR fails to beat `B_cs_ls` on `VAL`.
