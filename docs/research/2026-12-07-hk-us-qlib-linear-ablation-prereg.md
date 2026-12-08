# Pre-Registration: HK & US Qlib LinearModel vs Ensemble + Horizon & Feature Ablation Study (2026-12-07)

> Frozen BEFORE modifying `qlib_kernel.py` or executing any `LinearModel` ablation backtest or computing any `h=10/20` or `ohlcv_only` IC, Sharpe, or NautilusTrader return.

## 1. Background & Hypotheses

On 2026-12-06 (`docs/research/2026-12-06-hk-us-qlib-s1-report.md`, `PREREG_SHA256 43f69f7e...`), the 3-model Qlib `ensemble` (`LinearModel + LGBModel + DEnsembleModel`) at `h=5` failed S1 in both `fq_hk` (`K=1`, NT `-22.54%`, `SR=-1.873`) and `fq_us` (`K=19`, NT `-36.48%`, `SR=-1.442`), even though `LinearModel` (Ridge) achieved positive `val_neutral RankIC` in HK (`+0.0182`, `NW-t=+2.088`) and positive `val_tradable RankIC` in US (`+0.0194`, `NW-t=+1.400`). Diagnostic inspection attributed the failure to:
1. GBDT tree overfitting on short post-2022 training windows (`LGBModel`, `DEnsembleModel`);
2. Missing-fundamental `Fillna(0)` leaf collapse on non-S&P 500 Binance `bStock` equities in US transfer;
3. High 5-day rebalance turnover (`~30%/d`) eroding gross alpha under `5 bps + 3 bps` round-trip execution costs.

This study pre-registers two constrained ablations on the exact same `val` splits (with `holdout` strictly **SEALED**):

- **Track 1 (`fq_hk`, current ledger `K=1` -> `K=2..4`)**: Idea ID `qlib-hk-linear-ablation-v1` (change type `B`)
  - **Finite Grid (`3` candidate cells)**: `model_mode = "linear_only"` (`Qlib LinearModel(ridge)` alone, inner-CV `alpha in {50, 200, 1000, 5000}`) across horizons `h in {5, 10, 20}` HK trading days.
  - **Comparators**: Paired `Qlib ensemble` at the same `h` + cross-sectional `mom20` baseline (`$close / Ref($close, 20) - 1`) + `N = 200` per-date shuffled-score NautilusTrader placebos.
  - **Universes Evaluated**: Full cleaned `244`-stock HKEX universe (`topk=10, n_drop=3`) AND tradable `13`-stock Binance `HK_EQUITY` perpetual subset (`topk=4, n_drop=1`).

- **Track 2 (`fq_us`, current ledger `K=19` -> `K=20..25`)**: Idea ID `qlib-us-linear-ablation-v1` (change type `B`)
  - **Finite Grid (`6` candidate cells)**: `model_mode = "linear_only"` across `h in {5, 10, 20}` × `features in {"ohlcv_only", "with_fundamentals"}` (`ohlcv_only` uses purely the 158 Alpha158 price/volume features without SEC `FUND_*` covariates to eliminate S&P500-to-bStock missing-fundamental bias).
  - **Comparators**: Paired `Qlib ensemble` at the same `(h, features)` + `mom12_1` baseline (`close.shift(21) / close.shift(252) - 1`) + `N = 200` per-date shuffled-score NautilusTrader placebos on cleaned Binance `bStock` equities.

## 2. Splits, Leakage Controls & Execution Engine

- **Splits**: Strictly `scripts/factor_mining/panel.py:make_splits` with identical `MARKETS[market]['windows']` (`train=756`, `val=252`, `holdout` strictly **SEALED** and never touched) and exact purge `h + 2` days between `train` and `val`.
- **Execution Engine**: `scripts/backtest/nt_engine.py` (`NautilusTrader 1.222.0` + `QuantStats 0.0.86`), `market='equity'`, `bar_interval='1d'`, `execution='next_open'`, `commission=0.0005`, `slippage=0.0003`, `leverage=1.0`, gross `0.50` Long / `0.50` Short equal leg weights (`TopkDropout`).
- **Known Limitations**: Both `hk` (244 HKEX names) and `us` (`bStock` + `us_broad` S&P 500) retain survivorship bias in historical constituent lists; HK perpetual live transfer covers only 13 mapped `HK_EQUITY` names.

## 3. Pre-Registered Verdict & S1 Promotion Criteria

Evaluated per track strictly on `val` (total `3` trials logged to `fq_hk`, `6` trials logged to `fq_us`, or single summary record explicitly disclosing exact trial counts `N_hk=3, N_us=6` and Bonferroni/DSR multiple-testing count):

1. **Ablation Improvement vs `ensemble` (Mechanism Gate)**:
   - Best `linear_only` cell beats same-horizon `ensemble` on `NautilusTrader` net Sharpe and paired daily return (`Δ(linear - ensemble) > 0`, weekly-clustered `z_week_vs_ens > 0`).
2. **Absolute Signal & Cost-Adjusted Viability (`S1` Gate for `pipeline_lifecycle` candidate eligibility)**:
   - Signal `val_neutral RankIC > 0` with `nw_t >= 1.65` (and for `us`, `val_tradable RankIC > 0`);
   - `NautilusTrader` net annualized `Sharpe > 0` and net `total_return > 0`;
   - **Beats Momentum Baseline**: paired daily excess return vs momentum baseline (`mom20` / `mom12_1`) `> 0` with `z_week_vs_base >= 1.65`;
   - **Empirical Placebo Test**: `NautilusTrader` Sharpe exceeds `>= 95%` (`placebo_p < 0.05`) of `N = 200` per-date shuffled-score placebos (with Bonferroni-adjusted note across the `3` HK / `6` US grid cells).
3. **Verdict Tiers**:
   - `pass`: Clears BOTH Mechanism Gate AND all 4 S1 Gate conditions (plus positive HK Binance-subset transfer if targeting `fq_hk` live perpetuals, else explicitly scoped to `244`-stock HKEX research pool). Only a `pass` result justifies proposing a follow-up integration PR for `qlib_kernel` / `pipeline_lifecycle`.
   - `partial`: Clears Mechanism Gate (`linear_only` beats `ensemble` cleanly with `z_week_vs_ens > 0`) AND achieves positive IC (`nw_t >= 1.65`) or positive NT Sharpe, yet fails to beat momentum baseline (`mom20`/`mom12_1`) with `z_week_vs_base >= 1.65` or fails `placebo_p < 0.05`.
   - `fail`: Negative `val_neutral RankIC`, negative NT `Sharpe`, or fails to improve over `ensemble`.

Regardless of outcome, results are preserved verbatim in `docs/research/2026-12-07-hk-us-qlib-linear-ablation-report.md`, `data/evolution/ledger.jsonl`, `web/src/constants/researchLog.ts`, and `docs/research/quant-research-log.html`. Live/paper trader configurations in `data/data.db` remain untouched.
