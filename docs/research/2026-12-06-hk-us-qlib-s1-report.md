# HK & US Factor Mining Revival + Qlib Multi-Factor & Neutralization S1 Report (2026-12-06)

- **Pre-registration**: [2026-12-06-hk-us-qlib-s1-prereg.md](2026-12-06-hk-us-qlib-s1-prereg.md) (`PREREG_SHA256 = 43f69f7e546913b78fbfd367812462cacb3ce9db63959b954af1b33c47808005`)
- **Runner / Engine**: `scripts/factor_mining/qlib_s1_study.py` (`pyqlib==0.9.7` via `.venv-qlib`, `nautilus_trader==1.222.0` + `QuantStats 0.0.86`, `execution='next_open'`, `commission=0.0005`, `slippage=0.0003`, `leverage=1.0`, `N=200` NautilusTrader placebos per track)
- **Ledger Entries**: `data/evolution/ledger.jsonl` (`fq_hk` `K=1` -> `fail`; `fq_us` `K=19` -> `fail`)
- **Scope**: Live/paper strategy configs in `data/data.db` remained completely untouched; `scripts/factor_mining/evaluate.py` remained strictly frozen (`SHA256: 78f70129...`).

## 1. Root Causes Diagnosed & Engineering Fixes Delivered

1. **Mathematical Deadlock in Legacy Single-Factor Miner**: `evaluate.py` evaluates univariate raw expressions with non-overlapping blocks (`N/h = 146/73/37` on US/HK `h=5,10,20`) under cumulative Bonferroni `K` (`K_us = 27,570/h -> t_req = 4.773`, `K_hk = 2,674/h -> t_req = 4.280`). Seven HK factors cleared `val t >= 1.65` and net return > 0, yet all were rejected under Bonferroni `K`.
2. **Data & Universe Hygiene**:
   - **US (`us_universe`)**: Excluded 45 non-equity ETFs/leveraged/inverse ETPs (`SOXL`, `TQQQ`, `SQQQ`, `UVXY`, `NVDL`, `TSLL`, `AMDL`, `EWJ`, `EWY`, `SMH`, `TMF`, etc.) and 19 dead 404/short/HK-mismapped tickers (`CK`, `MINIMAX`, `SHI`, `TENCENT`, `Y`, `ZHIPU`, `BBX`, `QNTX`, `USDEX`, `ANT`, `SKHY`, etc.), added `BRKB -> BRK-B` Yahoo alias, enforced `instrumentType == 'EQUITY'` for non-benchmark fetches, and masked `volume <= 0` bars (`43` US bars).
   - **HK (`hk_universe.json`)**: Filtered `1,092` zero-volume holiday/half-day bars (`_yahoo_rows` & `panel.load_panels`), expanded liquid HKEX Main Board equities from `103` to **`244` verified stocks** (`245/245` refreshed with `0` failures), and mapped Binance `HK_EQUITY` perpetuals (`3986.HK` GigaDevice, `0992.HK` Lenovo, `1888.HK` KB Laminates, `0100.HK` MiniMax, `2513.HK` Zhipu, `0625.HK`, `0700.HK`, `1810.HK`, `9992.HK`, `1024.HK`, `3690.HK`, `1211.HK`).
3. **Mutation & LLM Bugs (`miner.py` / UI)**:
   - Fixed self-canceling mutations (`$open - $open = 0`, `$close / $close = 1`, `55/200` dead trials) and extreme power-denominator clones (`>3` exponent in `Pow`).
   - Built custom UI/API LLM settings editor (`GET/PUT /api/factor-mining/llm-config` + `FactorMiningPage.tsx` `LlmSettingsCard`) writing `data/factor_mining/llm_config.json` without hardcoding timed-out `openai` in `run_nightly.sh` or modifying `data.db`.
4. **Native Microsoft Qlib Kernel (`qlib_kernel.py` + `qlib_worker.py`)**:
   - Directly reuses `pyqlib==0.9.7` (`DataHandlerLP`, `RobustZScoreNorm`, `Fillna`, `CSZScoreNorm`, `DropnaLabel`, `DatasetH`, `LinearModel`, `LGBModel`, `DEnsembleModel`) inside isolated `.venv-qlib`, paired with causal per-date OLS neutralization against `[beta_60, size_proxy, vol_30, liq_30]` and Qlib-style `TopkDropout` execution, exposed in `GET /api/factor-mining/overview` and `QlibCard.tsx`.

## 2. Pre-Registered S1 Quantitative Results (`holdout` sealed)

### Track 1: HK (`fq_hk`, `K=1`, `qlib-hk-neutral-v1`)
- **Split**: `train 2022-04-12..2025-05-13`, purge `7d`, `val 2025-05-23..2026-05-27` (`250` NT trading days, `241` usable HKEX equities; `holdout` sealed).

| Model / Strategy (`hk`, `h=5`) | `val_raw` RankIC (`NW-t`) | `val_neutral` RankIC (`NW-t`) | `val_tradable` (13 Binance HK) | TopkDropout Net Ret / Sharpe / MaxDD (`nt_engine`) |
|---|---|---|---|---|
| Qlib `LinearModel` (Ridge α=5000) | **+0.01593** (**+2.034**) | **+0.01823** (**+2.088**) | -0.02265 (-0.728) | +1.44% / +0.1447 (panel L/S neutral) |
| Qlib `LGBModel` | +0.00370 (+0.506) | +0.00385 (+0.479) | -0.01240 (-0.362) | -7.86% / -0.7235 (panel L/S neutral) |
| Qlib `DEnsembleModel` | -0.01224 (-1.548) | -0.01375 (-1.680) | +0.00165 (+0.045) | +0.90% / +0.0947 (panel L/S neutral) |
| Qlib `ensemble` (NT `val` `TopkDropout 10/3`) | +0.00875 (+1.201) | +0.01020 (+1.227) | -0.02994 (-1.012) | **-22.54% / -1.8728 / -25.87%** (`1,264` fills) |
| **Baseline `mom20` (`TopkDropout 10/3`)** | — | — | — | **+42.58% / +2.0218 / -7.15%** (`1,269` fills) |
| Binance Subset Qlib (`TopkDropout 4/1`, 13 names) | — | — | -0.02994 (-1.012) | -24.81% / -1.4058 / -35.09% (`391` fills) |

- **Paired Comparison vs `mom20`**: mean daily diff `-24.74 bps/d`, `z_week = -2.4864` (`95% CI [-44.24, -5.24] bps/d`).
- **200 NautilusTrader Placebos**: mean Sharpe `-0.2896`, `p95` `+1.4891`, candidate beats `6.0%` (`p = 0.94`).
- **Verdict**: **`fail`**. Key finding: on the clean `244`-stock HKEX universe, **Qlib Ridge `LinearModel`** generalized positively (`val_neutral RankIC +0.0182, NW-t +2.088`), while complex tree models (`DEnsembleModel`/`LGBModel`) overfit short post-2022 HK training windows and concentrated 13-name Binance HK transfers lost cross-sectional statistical power. Meanwhile, simple 20-day cross-sectional momentum (`mom20`) on the expanded 241-stock clean HK pool returned **`+42.58%` (Sharpe `+2.022`, exceeding 95% of random TopkDropout portfolios)**.

### Track 2: US Broad-to-Tradable (`fq_us`, `K=19`, `qlib-us-broad-neutral-v1`)
- **Split**: `train 2022-05-31..2025-05-23` (`498` S&P 500 `us_broad` + cleaned `bStock` + SEC PIT fundamentals = `541` symbols, `166` features), `val 2025-06-05..2026-05-27` (`86` cleaned Binance `bStock` evaluation targets; `holdout` = `126` trading days `2026-06-08..2026-12-04` per `config.py`, strictly sealed).
- **Erratum**: The frozen prereg document (`PREREG_SHA256 = 43f69f7e...`) mistyped `holdout: 252` in §2 prose, whereas `config.py` and actual splits use `holdout: 126`; `holdout` was never opened and `PREREG_SHA256` was preserved unmodified. Also note that `results.json` stores the S1 snapshot prior to the post-S1 UI display fix restricting `topk_dropout` preview to disjoint `min(topk, len // 2)` slots (`hk/qlib_summary.json` refreshed cleanly).

| Model / Strategy (`us`, `h=5`) | `val_raw` RankIC (`NW-t`) | `val_neutral` RankIC (`NW-t`) | `val_tradable` (87 bStock) | TopkDropout Net Ret / Sharpe / MaxDD (`nt_engine`) |
|---|---|---|---|---|
| Qlib `LinearModel` (Ridge α=1000) | **+0.00883** (+1.164) | +0.00231 (+0.284) | **+0.01936** (+1.400) | +15.85% / +0.9646 (broad `val_raw` L/S) |
| Qlib `LGBModel` | -0.00990 (-1.056) | -0.01380 (-1.512) | -0.02370 (-2.100) | — |
| Qlib `DEnsembleModel` | -0.01104 (-1.122) | -0.01237 (-1.174) | -0.03763 (-2.967) | — |
| Qlib `ensemble` (NT `bStock` `TopkDropout 10/3`) | -0.00334 (-0.357) | -0.00850 (-0.867) | -0.00954 (-0.847) | **-36.48% / -1.4421 / -46.99%** (`1,257` fills) |
| **Baseline `mom12_1` (`TopkDropout 10/3`)** | — | — | — | **+34.37% / +1.0377 / -38.53%** (`1,085` fills) |

- **Paired Comparison vs `mom12_1`**: mean daily diff `-30.69 bps/d`, `z_week = -1.9699` (`95% CI [-61.22, -0.15] bps/d`).
- **200 NautilusTrader Placebos**: mean Sharpe `-0.2064`, `p95` `+1.5747`, candidate beats `14.0%` (`p = 0.86`).
- **Verdict**: **`fail`**. Key diagnostic finding: **domain shift & missing-fundamental leaf collapse** — non-S&P 500 `bStock` tickers lack SEC `fundamentals/panel_v1` coverage, causing `Fillna(0.0)` inside Qlib GBDT trees trained on S&P 500 to bucket missing-fundamental equities into identical leaf nodes (e.g., identical score `0.7981` across 8 `bStock` stocks on `2026-12-04`), while Ridge `LinearModel` still achieved positive `val_tradable` IC (`+0.0194`, `t=+1.40`).

## 3. Conclusions & Next Recommendations

1. **Honest Stage Classification**: Engineering implementation & native Qlib pipeline verified (`实现正确`, `qlib_summary.json` + UI + LLM settings live), while S1 incremental screening for the combined 3-model Qlib `ensemble` at `h=5` failed both `fq_hk` (`K=1`, `-24.74 bps/d`, `z=-2.49`) and `fq_us` (`K=19`, `-30.69 bps/d`, `z=-1.97`). No live/paper trading configuration is modified.
2. **Clear Quantitative Follow-ups (Separate Future Preregistrations)**:
   - On expanded clean **HK (`244` stocks)**, test **Qlib `LinearModel`-only (no GBDT) OR `mom20` blended with Ridge low-turnover Alpha158 (`h=10/20`)** as a dedicated new preregistered hypothesis, and evaluate **index-hedged / single-stock trend** rules on the 13 Binance `HK_EQUITY` contracts instead of cross-sectional relative value across 13 mega-caps.
   - On **US S&P 500 -> `bStock`**, train `LGBModel`/`DEnsembleModel` on **OHLCV-only Alpha158 when transferring to non-S&P 500 `bStock`** (removing SEC `FUND_*` leakage/leaf-collapse on uncovered names) or restrict fundamental-augmented trees strictly to S&P 500 constituents!
