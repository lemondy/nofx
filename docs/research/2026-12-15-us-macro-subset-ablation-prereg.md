# Pre-Registration: US Daily High-SNR Macro Subset Ablation S1 Study (2026-12-15)

> Frozen BEFORE computing any RankIC, backtest return, Sharpe, MaxDD, turnover, or placebo statistic for `A1`, `A2`, `A3`. Parameters and verdict rules below are immutable once hashed (`PREREG_SHA256`).

## 1. Motivation & Non-Duplication Audit

In `2026-12-14-us-macro-features-report.md` (`fq_us K=34`, `partial`), adding all 20 PIT macro & cross-asset features (`176 -> 196`) lifted MVO total return (`+39.85% -> +42.66%`) and Sharpe (`1.383 -> 1.407`, `placebo_p = 0.0476`), and lifted InvVol (`+46.15% -> +49.94%`, Sharpe `1.442 -> 1.458`, MaxDD `-15.39% -> -14.93%`), but diluted cross-sectional Ridge `val_neutral RankIC` (`0.01867 -> 0.01637`, `z_week = +0.15`).

Hypothesis: the 20-feature bundle mixed **high-frequency daily market-priced macro betas** with **low-frequency monthly/weekly step-function regime interactions** (`UNRATE`, `PAYEMS`, `EMRATIO`, `ICSA`, `CPIAUCSL`, `DFF.diff(60)`) and collinear rate series (`DGS10`, `DGS2`, `DFII10`), adding noise to Ridge regression in a 3-year training window (`756d`).

This study tests **3 compact, daily-only, high-SNR subsets** (4 to 6 features each) to determine whether pruning low-frequency and collinear terms yields a clean `screen_pass` increment over `Base` (`Alpha158 + Overnight/Intraday = 176f` + `Convex MVO`).

---

## 2. Frozen Subsets & Tracks

All 3 trials use `change_type="A"`, `us h=5 broad_to_tradable`, exact same `LinearModel` + `Convex MVO` (plus `InvVol` diagnostic), and strictly PIT-aligned data from `data/factor_mining/us/macro/`:

1. **`A1` (`qlib-us-macro-rates-v1`, `fq_us K=36`, `176 -> 180f`, subset `rates4`)**:
   - `RATE10_BETA60`, `RATE2_BETA60`, `RATE10_SHOCK5`, `RATE10_SHOCK20`
   - Tests pure daily Treasury yield curve sensitivity and short/medium-term rate-shock transmission.
2. **`A2` (`qlib-us-macro-risk-v1`, `fq_us K=37`, `176 -> 180f`, subset `risk4`)**:
   - `VIX_BETA60`, `VIX_SHOCK5`, `CREDIT_BETA60`, `DXY_BETA60`
   - Tests pure daily risk-appetite (VIX), credit spread (`-log(HYG/LQD)`), and USD (`UUP`) cross-sectional sensitivities.
3. **`A3` (`qlib-us-macro-core6-v1`, `fq_us K=38`, `176 -> 182f`, subset `core6`)**:
   - `RATE10_BETA60`, `RATE10_SHOCK5`, `VIX_BETA60`, `CREDIT_BETA60`, `DXY_BETA60`, `OIL_BETA60`
   - Compact 1-per-asset-class daily macro core (Rates, Volatility, Credit, USD, Crude Oil) + 5d rate shock, eliminating monthly step functions and redundant collinear betas.

---

## 3. Splits, Engine, Controls & Verdict Rules

- **Baseline**: Exact `Base` (`Alpha158 + Overnight/Intraday = 176f`, `include_macro=False`, `LinearModel` + `Convex MVO`) on the identical `preloaded_us_panels` universe.
- **Splits**: Strictly `panel.make_splits` `val` window (`holdout` strictly **SEALED**).
- **Engine & Costs**: Exclusively `scripts/backtest/nt_engine.py` (`NautilusTrader 1.222.0 + QuantStats 0.0.86`, `execution="next_open"`, `5 bps` commission + `3 bps` slippage).
- **Random Control**: `N = 20` matched cross-sectional random score placebos (`SEED = 20261215`) through the exact same MVO portfolio builder (shared null distribution for the identical `val` window and universe).
- **Pre-Registered Verdict Rules (per subset `A1..A3` vs `Base`)**:
  - **`screen_pass`**:
    - `val_neutral RankIC > base val_neutral RankIC` AND `val_neutral RankIC > 0` AND `val_tradable RankIC > 0`;
    - NautilusTrader paired daily excess `Δ(cand - base) > 0` with `z_week >= 1.65`;
    - `net_sharpe(cand) > net_sharpe(base)` and `abs(max_drawdown(cand)) <= 0.25`;
    - `placebo_p <= 0.10`.
  - **`partial`**:
    - (`val_neutral RankIC > base` AND `Δ > 0`) OR (`Δ > 0` AND `net_sharpe(cand) > net_sharpe(base)`), failing `z_week >= 1.65` or `placebo_p <= 0.10`.
  - **`fail`**: Otherwise.

All 3 trials (including failures) will be recorded in `docs/research/2026-12-15-us-macro-subset-ablation-report.md`, `data/evolution/ledger.jsonl`, `web/src/constants/researchLog.ts`, and `docs/research/quant-research-log.html`. Formal live trading configs remain untouched.
