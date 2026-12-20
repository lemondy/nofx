# US `us_sue4` 8-Fold Rolling Walk-Forward S1 Report (2018–2026H1)

- **Generated**: 2026-12-18T17:07:47.395812+00:00
- **Preregistration**: `docs/research/2026-12-18-us-sue4-walkforward-prereg.md` (`SHA-256: 5f4fa46e8a24bbffd88d1f685a38215a4af041f419fa313879f1fe92d5fa9a1f`)
- **Engine**: `scripts/backtest/nt_engine.py` (NautilusTrader 1.222.0 + QuantStats, `SEED = 20261218`, `PLACEBO_DRAWS = 20`, `holdout 2026-06-18+` **SEALED**)
- **Stitched OOS Window**: `2018-01-02` -> `2026-06-08` (2119 trading days, 424 5-day rebalances)
- **Verdict**: **`fail`** (gates: `{'ic_ok': False, 'sr_ok': False, 'dd_ok': False, 'z_ok': False, 'p_ok': True, 'cons_ok': False}`)

## 1. Stitched 8.5-Year OOS Summary

| Portfolio | Variant | Mean Broad IC | Mean Trad IC | Total Return | Sharpe | MaxDD | Paired bps/d (z_w) | Placebo p |
|---|---|---:|---:|---:|---:|---:|---|---:|
| **MVO (Primary)** | `base_180` | +0.00365 | -0.00212 | +11.21% | 0.162 | -50.59% | baseline | — |
| **MVO (Primary)** | **`sue4_184`** | **+0.00454** | **-0.00106** | **+7.20%** | **0.140** | **-58.59%** | **-0.17 (z=-0.17)** | **0.0476** |
| InvVol (Diag) | `base_180` | — | — | -4.65% | 0.030 | -32.71% | baseline | — |
| InvVol (Diag) | `sue4_184` | — | — | -9.38% | -0.015 | -46.04% | -0.25 (z=-0.27) | — |

- **Cross-Regime Consistency**: Broad RankIC improved in **5/8** folds; MVO paired excess return positive in **2/8** folds.

## 2. Sub-Period Breakdown (MVO)

| Sub-Period | Base Ret / SR / DD | SUE4 Ret / SR / DD | Paired bps/d (z_w) |
|---|---|---|---|
| `pre_2022_2018_2021` | -14.67% / -0.214 / -38.18% | -17.43% / -0.274 / -39.35% | -0.33 (z=-0.32) |
| `post_2022_2022_2026h1` | +23.59% / 0.323 / -44.38% | +21.98% / 0.310 / -49.64% | -0.11 (z=-0.07) |

## 3. Year-by-Year Fold Breakdown

| Fold | Test Window | Base -> Cand Broad IC | Base -> Cand Trad IC | Base -> Cand MVO Ret | Base -> Cand MVO SR | Paired bps/d (z_w) |
|---|---|---|---|---|---|---|
| `2018` | `2018-01-02..2018-12-31` | +0.0105 -> +0.0089 | -0.0054 -> +0.0033 | -17.78% -> -19.20% | -1.579 -> -1.765 | -0.71 (z=-0.36) |
| `2019` | `2019-01-02..2019-12-31` | +0.0179 -> +0.0195 | -0.0166 -> -0.0209 | -12.51% -> -13.51% | -1.352 -> -1.437 | -0.45 (z=-0.25) |
| `2020` | `2020-01-02..2020-12-31` | +0.0074 -> +0.0087 | -0.0124 -> -0.0141 | +0.29% -> +2.49% | 0.103 -> 0.228 | +0.87 (z=+0.42) |
| `2021` | `2021-01-04..2021-12-31` | +0.0028 -> +0.0025 | +0.0063 -> +0.0046 | +19.15% -> +16.03% | 1.207 -> 1.048 | -1.07 (z=-0.46) |
| `2022` | `2022-01-03..2022-12-30` | -0.0132 -> -0.0128 | -0.0015 -> -0.0021 | +1.36% -> +0.25% | 0.168 -> 0.113 | -0.47 (z=-0.17) |
| `2023` | `2023-01-03..2023-12-29` | -0.0031 -> -0.0020 | -0.0264 -> -0.0246 | -20.29% -> -24.49% | -1.097 -> -1.486 | -2.26 (z=-0.77) |
| `2024` | `2024-01-02..2024-12-31` | -0.0163 -> -0.0163 | +0.0075 -> +0.0076 | +8.02% -> +2.86% | 0.426 -> 0.241 | -1.89 (z=-0.69) |
| `2025-2026H1` | `2025-01-02..2026-06-08` | +0.0232 -> +0.0278 | +0.0315 -> +0.0377 | +47.05% -> +62.21% | 1.200 -> 1.449 | +2.81 (z=+0.72) |
