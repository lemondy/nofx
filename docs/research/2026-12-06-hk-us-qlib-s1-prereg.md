# Pre-Registration: HK & US Qlib Multi-Factor ML + Cross-Sectional Neutralization S1 Validation (2026-12-06)

> Frozen BEFORE executing any real-market validation backtests or inspecting real HK/US Qlib IC, Sharpe, or NautilusTrader portfolio returns.

## 1. Tracks, Hypotheses & Baselines

- **Track 1 (`fq_hk`)**: Idea ID `qlib-hk-neutral-v1` (change type `B`)
  - **Universe**: Cleaned, expanded HKEX Main Board equities (`scripts/factor_mining/hk_universe.json`, expanded from 103 to ~244 liquid HKEX equities; zero-volume half-day/holiday bars excluded via `panel.py`/`data_fetch.py`), plus transfer target subset = Binance `HK_EQUITY` perpetuals (`binance_map`, ~13–15 HKEX equities).
  - **Model Pipeline**: Real Microsoft Qlib (`pyqlib==0.9.7`) `DataHandlerLP` + `RobustZScoreNorm` (fit on purged `train` only) + `Fillna` + `CSZScoreNorm` + `DropnaLabel` + `DatasetH`, trained on style-neutralized (`beta_60` vs `2800.HK`, `size_proxy`, `vol_30`, `liq_30`) Alpha158 features against style-neutralized `h=5` forward excess returns using purged inner-CV ensemble (`LinearModel(ridge)` + `LGBModel` + `DEnsembleModel`), strictly blind to `val` and sealed `holdout`.
  - **Portfolio Rule**: `TopkDropout` (`topk=10`, `n_drop=3` on full clean HK pool; `topk=4`, `n_drop=1` on Binance HK subset), rebalance every `h=5` HK trading days, gross 1.0x Long / 1.0x Short (`+0.50` / `-0.50` equal leg weights) executed via `scripts/backtest/nt_engine.py:run_portfolio` (`market='equity'`, `execution='next_open'`, `commission=0.0005`, `slippage=0.0003`, `leverage=1.0`).
  - **Baseline (`B_hk`)**: 20-day cross-sectional momentum (`$close / Ref($close, 20) - 1`) with identical `TopkDropout` portfolio mechanics on the same HK panel, plus `N=200` per-date shuffled-score placebos.

- **Track 2 (`fq_us`)**: Idea ID `qlib-us-broad-neutral-v1` (change type `B`)
  - **Training Universe**: S&P 500 `data/factor_mining/us_broad` (~498 equities) merged with cleaned Binance `bStock` operating equities (`data/factor_mining/us` excluding `US_EXCLUDED` 45 ETFs/leveraged/inverse ETPs & short/dead tickers) + PIT SEC fundamentals (`data/factor_mining/fundamentals/panel_v1`: `FUND_GPA`, `FUND_ROE`, `FUND_BM`, `FUND_EP`, `FUND_SP`, `FUND_ACC`, `FUND_AG`, `FUND_EG`, `market_cap`), strictly purged before `val`.
  - **Evaluation / Transfer Target**: Cleaned Binance `bStock` US operating equities (`~140–151` symbols; `BRKB` mapped from Yahoo `BRK-B`; no leveraged ETFs or pseudo tokens).
  - **Model Pipeline**: Same native Qlib (`pyqlib==0.9.7`) `DataHandlerLP` + OLS style neutralization (`beta_60` vs `SPY`, `log(market_cap)` fallback `liq_30`, `vol_30`, `liq_30`) + Alpha158 + PIT fundamentals + purged inner-CV (`LinearModel` + `LGBModel` + `DEnsembleModel`), horizon `h=5`.
  - **Portfolio Rule**: `TopkDropout` (`topk=10`, `n_drop=3`, `+0.50` Long / `-0.50` Short equal weights) rebalanced every `h=5` SPY trading days on cleaned Binance `bStock` equities via `scripts/backtest/nt_engine.py:run_portfolio` (`market='equity'`, `execution='next_open'`, `commission=0.0005`, `slippage=0.0003`, `leverage=1.0`).
  - **Baseline (`B_us`)**: 12-1 momentum (`close.shift(21) / close.shift(252) - 1`, matching frozen `us_ml_multifeature_study.py` baseline) with identical `TopkDropout` portfolio mechanics on cleaned `bStock`, plus `N=200` per-date shuffled-score placebos.

## 2. Time Splits & Leakage Controls

- Both markets use `scripts/factor_mining/panel.py:make_splits` with `MARKETS[market]['windows'] = {train: 756, val: 252, holdout: 252}` and exact purge `h + 2 = 7` trading days between `train` and `val`.
- **S1 evaluates ONLY inside `val` (252 trading days); `holdout` (last 252 trading days) remains 100% SEALED.**
- Early stopping (`LGBModel`, `DEnsembleModel`) and Ridge `alpha` grid `(50, 200, 1000, 5000)` are chosen exclusively inside a chronologically purged sub-split strictly within `train` (`72%` fit / `7d` purge / `28%` inner-valid), never touching `val`.
- Zero random search / post-hoc tuning on `val`: fixed hyperparameters committed before running.

## 3. Primary Metrics & Pass / Fail Bar

For each track independently (`fq_hk`, `fq_us`):
1. **Signal Quality (`val` RankIC)**: `val_neutral` / `val_raw` mean daily Spearman RankIC > 0 with Newey-West (`lag=4`) `t >= 1.65`.
2. **NautilusTrader Execution (`next_open`, net of 5bp fee + 3bp slippage/side)**:
   - Portfolio annualized Sharpe > `0.0` and positive paired daily excess return vs baseline (`Δ > 0`);
   - Weekly block-clustered `z_week >= 1.65`;
   - **Empirical placebo rank**: outperforms `>= 95%` (`p < 0.05`) of `N = 200` per-date shuffled-score NautilusTrader / fast matched-cost placebos (evaluated using exact daily Open-to-Open execution net of same fee/slippage, and verified top candidate vs baseline directly inside NautilusTrader `nt_engine.run_portfolio`).
3. **Verdict Mapping**:
   - `pass`: clears (1) Signal RankIC `nw_t >= 1.65` AND (2) NautilusTrader net Sharpe > 0, `Δ vs baseline > 0`, `z_week >= 1.65`, placebo `p < 0.05` (with Binance subset also positive for HK transfer).
   - `partial`: clears RankIC bar or NT beats baseline with `z_week > 0`, without full statistical significance across all checks.
   - `fail`: fails baseline comparison (`z_week <= 0`) or negative out-of-sample IC / net Sharpe <= 0.
4. Regardless of outcome, both S1 results are appended faithfully to `data/evolution/ledger.jsonl`, documented in `docs/research/2026-12-06-hk-us-qlib-s1-report.md`, and logged in `web/src/constants/researchLog.ts` + `docs/research/quant-research-log.html`. Live/paper trading configs in `data/data.db` remain untouched.
