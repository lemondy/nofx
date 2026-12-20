# Pre-Registration: Crypto Multi-Engine Fusion — Bi-Directional `EMA6/60` CTA & Weekend 38h (`1h`) Mean-Reversion S1 Study (2026-12-12)

> Frozen BEFORE executing any backtest or computing any return, Sharpe, Calmar, MaxDD, or placebo statistic for H1, H2, or H3. Parameters and verdict rules below are immutable once hashed (`PREREG_SHA256`).

## 1. Motivation & Non-Duplication Audit

Following user inspection of a multi-engine crypto options architecture (`MA30周内卖权 + 周末38h铁蝶/1h宽跨 + EMA6/60买权多引擎分散`), `nofx` has no options chain/Greeks/Portfolio-Margin execution adapter (`trader/` trades linear perpetuals and spot only, and VRP theta does not exist on linear perpetuals). However, three structural mechanisms *are* natively testable inside `nofx`'s perpetual framework (`NautilusTrader 1.222.0` + NAS `crypto_klines` `1h` data):

1. **Multi-Engine Orthogonality**: `fq_crypto` strategies currently concentrate exclusively in daily cross-sectional long/short equity-style factors (`B_cs_ls`). Combining orthogonal time-series CTA and weekend intraday mean-reversion sub-engines at moderate capital weights may improve Calmar and compress MaxDD.
2. **Bi-Directional `EMA6/EMA60` CTA (`H1`)**: Prior `fq_crypto K=19` (`tsmom30-majors7`, `fail`) tested **long-only/cash** 30d momentum, which could only hold cash during bear markets (`-8.37%`). Here we test **symmetric bi-directional `EMA6/EMA60` (`+1` long / `-1` short)** trend-following on the 10 most liquid majors, combined `50/50` with `B_cs_ls`.
3. **Weekend 38h (`Sat 00:00 .. Sun 14:00 UTC`) Hourly Mean-Reversion (`H2`)**: Prior `fq_crypto` ledger (`K=1..31`) contains zero weekend-session vs weekday-session strategy studies. Exploiting thinner weekend institutional flow, we test a dedicated `1h` cross-sectional mean-reversion sub-engine active exclusively over the 38-hour weekend window (`Sat 00:00` through `Sun 14:00 UTC` flat, tight `5%` 1h stop), both standalone and blended `50/50` with `B_cs_ls`.

Explicitly **excluded** (already closed): long-only/cash 30d TSMOM (`K=19`), 1h Engle-Granger Copula pairs (`K=20`), crypto short backfill (`K=26`), DVOL sizing (`crypto_llm K=3`), and correlation scaler (`crypto_llm K=4`).

---

## 2. Frozen Hypotheses, Tracks & Exact Parameter Grids

Total primary trials pre-registered: **3** (`fq_crypto K=32, 33, 34`, all `change_type="E"`), logged to `data/evolution/ledger.jsonl`.

### Baseline (`B_cs_ls`) & Fixed Liquid Universe
- **Baseline (`B_cs_ls`)**: Active `data/factor_mining/crypto/ensemble.json` + `zoo.json` `h=3` cross-sectional ensemble using production `ls_invvol_protected_v1` (`top/bottom 20%`, short exclusions `ret7 >= P90` and `listing < 90d`, `0.50/-0.50` capped `0.10`, `20%/20%` stops, historical funding carry) on `VAL` and `HOLDOUT`.
- **10-Coin Majors Universe (H1 & H2 sub-engines)**:
  `["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT", "ADAUSDT", "AVAXUSDT", "LINKUSDT", "LTCUSDT"]` (all verified contiguous `2020-09..2026-11-18` in NAS `crypto_klines`).
- **Splits (Aligned to NAS `1h` end `2026-11-18`)**:
  - `VAL = ("2025-05-30", "2026-05-24")`
  - `HOLDOUT = ("2026-05-30", "2026-11-17")`

### H1 (`fq_crypto K=32`) — Bi-Directional `EMA6/EMA60` CTA + 50/50 Multi-Engine Blend
- **Idea ID**: `fq-crypto-ema6-60-blend-v1`
- **Sub-Engine `CTA_EMA6_60` (`1d` NautilusTrader, `next_open`, `5bp+3bp`, `CarryConfig`, `20%/20%` stops)**:
  - On daily closes `<= d`, compute `EMA6` (`span=6`) and `EMA60` (`span=60`) and `30d` return volatility (`min_periods=20`).
  - Signal: `sig_i = +1` if `EMA6 > EMA60`, `-1` if `EMA6 < EMA60`, else `0`.
  - Sizing: inverse-volatility weighted across active coins (`sum(|w_i|) = 1.0`, cap `|w_i| <= 0.20`).
  - Rebalance trigger: when any coin's `sig_i` changes sign OR every 7 calendar days (`day_idx % 7 == 0`) to prevent daily volatility jitter churn.
- **Tested Portfolio**: Exact `50/50` daily capital blend `0.50 * r(B_cs_ls) + 0.50 * r(CTA_EMA6_60)` vs `B_cs_ls`. (Standalone `CTA_EMA6_60` metrics reported as diagnostic `D2`.)
- **Random Control (`N = 20`, `SEED = 20261212`)**: Circularly time-shifted/permuted `CTA` sign streams per coin (preserving cross-sectional and serial persistence structure) evaluated via `nt_engine` and blended `50/50` with `B_cs_ls`.

### H2 (`fq_crypto K=33`) — Weekend 38h (`Sat 00:00 .. Sun 14:00 UTC`) `1h` Mean-Reversion + 50/50 Blend
- **Idea ID**: `fq-crypto-weekend38h-blend-v1`
- **Sub-Engine `Weekend38h` (`1h` NautilusTrader `PortfolioEngineSession`, `bar_interval="1h"`, `next_open`, `5bp+3bp`, `CarryConfig`, `PortfolioRiskOverlay(long_stop_pct=0.05, short_stop_pct=0.05)`)**:
  - **Window**: Rebalances evaluated every `6h` during weekend active slots (`Sat 00:00, 06:00, 12:00, 18:00` and `Sun 00:00, 06:00, 12:00 UTC`); at `Sun 13:00 UTC` bar close (fills `Sun 14:00 UTC` `next_open`), **all positions strictly flatten to `0.0`** (zero weekday exposure).
  - **Causal Signal at active 6h slot `t`**: `ret12h[i] = close[i, t] / close[i, t-12] - 1`, `ex12h[i] = ret12h[i] - mean_j(ret12h[j])`, `z_mr[i] = ex12h[i] / (std_72h(ex12h[i]) + 1e-8)`.
  - **Allocation**: Only enter/hold when cross-sectional spread `max(z_mr) - min(z_mr) >= 2.5` (otherwise flatten to `0.0`); long top-2 most oversold (`min z_mr`, `+0.25` each = `+0.50`), short bottom-2 most overbought (`max z_mr`, `-0.25` each = `-0.50`).
- **Tested Portfolio**: Resample `Weekend38h` `1h` equity curve to UTC daily `23:59` equity, compute daily returns `r(Weekend38h)`, and evaluate `0.50 * r(B_cs_ls) + 0.50 * r(Weekend38h)` vs `B_cs_ls`. (Standalone `Weekend38h` metrics reported as diagnostic `D3`.)
- **Random Control (`N = 20`, `SEED = 20261212`)**: Matched random long-2 / short-2 assignments from the 10 majors on the exact same active weekend rebalance timestamps (and flat whenever `Weekend38h` is flat), run natively through `1h` NautilusTrader `PortfolioEngineSession` and blended `50/50` with `B_cs_ls`.

### H3 (`fq_crypto K=34`) — Full 3-Engine Portfolio (`0.40 * B_cs_ls + 0.35 * CTA_EMA6_60 + 0.25 * Weekend38h`)
- **Idea ID**: `fq-crypto-multi-engine-3way-v1`
- **Tested Portfolio**: Daily mark-to-market capital blend `0.40 * r(B_cs_ls) + 0.35 * r(CTA_EMA6_60) + 0.25 * r(Weekend38h)` vs `B_cs_ls` (`VAL` + `HOLDOUT`), with 20 matched 3-engine placebo blends using `(Placebo_CTA[i], Placebo_Weekend[i])`.

### Non-K Diagnostic (`D1`)
- Attribute `B_cs_ls` daily returns on `VAL + HOLDOUT` across Weekdays (`Mon–Fri` UTC) vs Weekends (`Sat–Sun` UTC) to diagnose whether `B_cs_ls` exhibits weekend alpha decay.

---

## 3. Execution Engine, Cost Assumptions & Verdict Rules

- **Backtest Engine**: Exclusively `scripts/backtest/nt_engine.py` (`NautilusTrader 1.222.0` + `QuantStats 0.0.86`, `execution="next_open"`, `initial_capital=100_000.0`, `periods_per_year=365` daily / `8760` hourly).
- **Costs**: `commission = 0.0005` (5 bps/side), `slippage = 0.0003` (3 bps/side), plus historical 8h funding carry (`nt_engine.CarryConfig`).
- **Pre-Registered Verdict Rules (`fq_crypto`, `VAL` primary + `HOLDOUT` confirmation)**:
  1. **`screen_pass`**:
     - `VAL` paired daily excess `Δ(candidate - B_cs_ls) > 0` with `z_week >= 1.65` AND `HOLDOUT` paired `Δ >= 0`;
     - `net_sharpe(candidate) > net_sharpe(B_cs_ls)` and `abs(max_drawdown(candidate)) <= 0.25` (or improves vs `B_cs_ls`);
     - `placebo_p <= 0.10` on `VAL` (`N = 20` matched placebos).
  2. **`partial`**:
     - Positive `Δ(VAL) > 0` AND (`net_sharpe(candidate) > net_sharpe(B_cs_ls)` or lower MaxDD on both `VAL` and `HOLDOUT`), but fails `z_week >= 1.65`, `placebo_p <= 0.10`, or `HOLDOUT Δ >= 0`.
  3. **`fail`**:
     - `Δ(VAL) <= 0` or `net_sharpe(candidate) <= net_sharpe(B_cs_ls)`.

All 3 trials (including failures) will be recorded verbatim in `docs/research/2026-12-12-crypto-multi-engine-weekend-report.md`, `data/evolution/ledger.jsonl`, `web/src/constants/researchLog.ts`, and `docs/research/quant-research-log.html`. Formal live trading configs remain untouched.
