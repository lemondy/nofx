# HK & US Qlib LinearModel vs Ensemble + Horizon & Feature Ablation Report (2026-12-07)

- **Pre-registration**: [2026-12-07-hk-us-qlib-linear-ablation-prereg.md](2026-12-07-hk-us-qlib-linear-ablation-prereg.md) (`PREREG_SHA256 = cd1ffe51a50c74199e308ef7bacc3c39d9a1aa94a2c813630ca2b6f58b5d980c`, unedited after freeze)
- **Runner / Engine**: `scripts/factor_mining/qlib_linear_ablation_study.py` (`pyqlib==0.9.7` via `.venv-qlib`, `nautilus_trader==1.222.0` + `QuantStats 0.0.86`, `execution='next_open'`, `commission=0.0005`, `slippage=0.0003`, `leverage=1.0`, `N=200` NautilusTrader per-date shuffled-score placebos per `(market, horizon)`)
- **Raw Output**: [2026-12-07-hk-us-qlib-linear-ablation-results.json](2026-12-07-hk-us-qlib-linear-ablation-results.json)
- **Ledger Entries**: `data/evolution/ledger.jsonl` (`fq_hk` `K=2`, `trials_tested=3`, `verdict='partial'`; `fq_us` `K=20`, `trials_tested=6`, `verdict='partial'`)
- **Scope**: Research scripts & reports only; `data/data.db` live/paper configs, `scripts/factor_mining/evaluate.py`, and production `qlib_kernel` defaults remained untouched. `holdout` remained 100% SEALED.

---

## 1. Track 1 — HK (`fq_hk`, `K=2`, `241` HKEX Main Board Equities + `13` Binance Perp Subset)

Baseline comparators: same-horizon 3-model `ensemble` and `mom20` `TopkDropout` (`10/3`), `val` window `2025-05-23..2026-05-27`.

| Horizon | `LinearModel` `val_raw / val_neutral` RankIC (`NW-t`) | `LinearModel` NT Ret / Sharpe / MaxDD | `ensemble` NT Ret / Sharpe / MaxDD | `mom20` NT Ret / Sharpe / MaxDD | Paired `Lin − Ens` (`z_week`) | Paired `Lin − mom20` (`z_week`) | 13-Perp Subset `Lin` vs `Ens` | Placebo Rank (`p`) | Verdict |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `h=5` | `+0.0158 (+2.02)` / `+0.0181 (+2.08)` | `-0.89% / -0.017 / -11.62%` | `-13.50% / -1.078 / -23.68%` | `+42.58% / +2.022 / -7.15%` | `+5.40 bps/d (+1.32)` | `-14.96 bps/d (-1.62)` | `-18.05%` (`SR -0.94`) vs `-16.14%` (`SR -0.76`) | `56.5% (0.435)` | `partial` |
| `h=10` | `+0.0116 (+1.17)` / `+0.0123 (+1.13)` | `+14.42% / +1.319 / -6.59%` | `-4.31% / -0.287 / -15.36%` | `+31.73% / +1.703 / -7.42%` | `+7.06 bps/d (+1.38)` | `-5.99 bps/d (-0.75)` | `-8.59%` (`SR -0.28`) vs `+8.42%` (`SR +0.49`) | `94.0% (0.060)` | `partial` |
| **`h=20`** | `+0.0071 (+0.50)` / `+0.0132 (+0.89)` | **`+31.42% / +1.643 / -9.69%`** | `-0.94% / -0.010 / -10.56%` | `+28.14% / +1.563 / -9.45%` | **`+11.59 bps/d (+1.48)`** | **`+1.05 bps/d (+0.11)`** | **`+25.67%` (`SR +1.35`)** vs `-17.15%` (`SR -1.01`) | `94.0% (0.060)` | **`partial`** |

**Key HK Findings**:
1. Dropping overfitting GBDT models (`LGBModel`, `DEnsembleModel`) improved NautilusTrader performance at **every single horizon**: `+12.6 pp` at `h=5`, `+18.7 pp` at `h=10`, and **`+32.4 pp` at `h=20`**.
2. Extending the rebalance horizon from `h=5` (`1,268` fills, `$1,668` commission) to `h=20` (`305` fills, `$554` commission) turned HK `LinearModel` from slightly negative (`-0.89%`) into **`+31.42%` (`Sharpe +1.643`, `MaxDD -9.69%`)** — beating both `ensemble` (`-0.94%`) and `mom20` (`+28.14%`, `Sharpe +1.563`) on the 241-stock pool AND achieving **`+25.67%` (`Sharpe +1.345`, `MaxDD -17.21%`)** on the 13 tradable Binance `HK_EQUITY` perpetuals (where `h=20 ensemble` lost `-17.15%`).
3. Why `partial` (not `pass`): at `h=20`, `placebo_p = 0.060` (`94.0%`, 1% below the 95% cutoff, `p95 SR = 1.7126` vs `1.6427`), and `z_week` vs `mom20` is `+0.106` (< `1.65`).

---

## 2. Track 2 — US (`fq_us`, `K=20`, `S&P 500 -> 86` Cleaned Binance `bStock` Equities)

Baseline comparators: same-cell `ensemble` and `mom12_1` `TopkDropout` (`10/3`), `val` window `2025-06-05..2026-05-27`.

| Horizon | Feature Set | `LinearModel` `val_neutral / val_tradable` RankIC (`NW-t`) | `LinearModel` NT Ret / Sharpe / MaxDD | `ensemble` NT Ret / Sharpe / MaxDD | `mom12_1` NT Ret / Sharpe / MaxDD | Paired `Lin − Ens` (`z_week`) | Paired `Lin − mom12_1` (`z_week`) | Placebo Rank (`p`) | Verdict |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---|
| **`h=5`** | **`ohlcv_only`** | **`+0.0197 (+2.54)` / `+0.0391 (+2.68)`** | **`+32.81% / +1.440 / -10.98%`** | `+29.20% / +1.244 / -17.71%` | `+34.37% / +1.038 / -38.53%` | `+0.98 bps/d (+0.09)` | `-1.98 bps/d (-0.11)` | **`95.5% (0.045)`** | **`partial`** |
| `h=5` | `with_fundamentals` | `+0.0025 (+0.29)` / `+0.0205 (+1.47)` | `-14.67% / -0.445 / -35.21%` | `-31.31% / -1.237 / -40.86%` | `+34.37% / +1.038 / -38.53%` | `+8.65 bps/d (+0.90)` | `-19.07 bps/d (-1.29)` | `45.0% (0.550)` | `fail` |
| `h=10` | `ohlcv_only` | `+0.0147 (+1.52)` / `+0.0528 (+3.13)` | `+24.45% / +0.962 / -20.46%` | `+34.98% / +1.189 / -24.35%` | `+46.26% / +1.283 / -37.86%` | `-3.52 bps/d (-0.43)` | `-7.45 bps/d (-0.65)` | `84.0% (0.160)` | `fail` |
| `h=10` | `with_fundamentals` | `-0.0080 (-0.70)` / `+0.0227 (+1.45)` | `+7.32% / +0.403 / -22.17%` | `-2.60% / +0.147 / -24.35%` | `+46.26% / +1.283 / -37.86%` | `+1.99 bps/d (+0.22)` | `-13.34 bps/d (-1.07)` | `68.0% (0.320)` | `partial` |
| **`h=20`** | **`ohlcv_only`** | `+0.0090 (+0.87)` / **`+0.0735 (+3.82)`** | **`+47.69% / +1.408 / -26.41%`** | `-0.28% / +0.170 / -22.22%` | `+42.39% / +1.078 / -39.13%` | **`+15.22 bps/d (+1.31)`** | `+0.02 bps/d (+0.00)` | `92.5% (0.075)` | **`partial`** |
| `h=20` | `with_fundamentals` | `-0.0272 (-2.22)` / `+0.0232 (+1.44)` | `+9.00% / +0.428 / -28.76%` | `-22.40% / -0.384 / -42.61%` | `+42.39% / +1.078 / -39.13%` | `+13.91 bps/d (+1.60)` | `-10.09 bps/d (-0.69)` | `65.0% (0.350)` | `partial` |

**Key US Findings**:
1. **The missing-fundamental `Fillna(0)` bug was the single largest source of loss in US transfer**: stripping `FUND_*` (`ohlcv_only`, 158 pure Alpha158 features) improved `h=5` `LinearModel` by **`+47.5 pp`** (`-14.67%` -> **`+32.81%`**) and `h=20` by **`+38.7 pp`** (`+9.00%` -> **`+47.69%`**), and even rescued `h=5 ensemble` from `-31.31%` to `+29.20%`.
2. **`h=5, ohlcv_only LinearModel`** delivered `+32.81%` (`Sharpe +1.440`), **`3.5×` lower MaxDD** (`-10.98%` vs `mom12_1` `-38.53%`), `val_tradable RankIC +0.0391 (NW-t +2.682)`, and beat **`95.5%` (`p = 0.045 < 0.05`)** of 200 NautilusTrader placebos. **`h=20, ohlcv_only LinearModel`** reached **`+47.69%` (`Sharpe +1.408`)** with `val_tradable RankIC +0.0735 (NW-t +3.820, 91.7% positive months)`, though `placebo_p = 0.075`.
3. Why `partial`: neither `h=5` nor `h=20` achieved `z_week >= 1.65` above `mom12_1` on raw daily return (because `mom12_1` also returned `+34%..+42%` at `-38%..-39%` drawdown), even though risk-adjusted Sharpe (`1.44` vs `1.04`) and drawdown (`-10.98%` vs `-38.53%`) were materially superior. Note also multiple-testing caution: `6` US grid cells were tested (`p = 0.045` before Bonferroni `×6`).

---

## 3. Conclusion & Recommended Minimal Integration Option

- **Diagnostic Verdict**: **`增量筛选通过 / 值得讨论作为 `partial` 纸面候选`**（严格按预注册均标记为 `partial`，因未同时以 `z >= 1.65` 显著超越高波动动量基线及经受多重检验折扣；但相比原有 `-22.5%` / `-36.5%` 的默认 `ensemble` 配置，消融直接验证了**去掉树模型 + 去掉缺口基本面 + 港股改 `h=20` 降换手**带来 `+32 pp` 至 `+69 pp` 的稳定改善）。
- **Smallest Clean Engineering Integration (if user approves applying to nightly `pipeline_lifecycle` -> paper simulation)**:
  1. In `qlib_kernel.py`: default `us` to `include_fundamentals=False` (`ohlcv_only`) when transferring to non-S&P500 `bStock`, and use `h=20` for `hk` `qlib_kernel` / `pipeline_lifecycle`;
  2. In `qlib_kernel.py` / `pipeline_lifecycle.py`: score/select **`LinearModel`** instead of the 3-model GBDT `ensemble` for `us` and `hk` candidate targets (`quant_targets_candidate.json`), routing into isolated S2 paper validation pairs (`data/promotion/fq_pairs.json`) with **zero live trader edits**.
